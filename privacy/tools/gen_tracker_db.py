#!/usr/bin/env python3
#
# Copyright (C) 2026 VoltageOS
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Builds the tracker signature database.

Every violation is collected and reported; the exit status is non-zero if any
was found, so a bad seed file cannot reach a build.
"""

import argparse
import csv
import hashlib
import os
import re
import sqlite3
import sys

CATEGORIES = {
    "ADVERTISING": 1 << 0,
    "ANALYTICS": 1 << 1,
    "SOCIAL": 1 << 2,
    "CRASH": 1 << 3,
    "PUSH": 1 << 4,
    "FINGERPRINT": 1 << 5,
    "CDN": 1 << 6,
}

BLOCKABLE = (
    CATEGORIES["ADVERTISING"]
    | CATEGORIES["ANALYTICS"]
    | CATEGORIES["SOCIAL"]
    | CATEGORIES["CRASH"]
    | CATEGORIES["PUSH"]
    | CATEGORIES["FINGERPRINT"]
)

BALANCED = CATEGORIES["ADVERTISING"] | CATEGORIES["ANALYTICS"]

SHARED_INFRA = (
    "googleapis.com",
    "gstatic.com",
    "cloudfront.net",
    "amazonaws.com",
    "azureedge.net",
    "akamai.net",
    "akamaiedge.net",
    "akamaihd.net",
    "akamaitechnologies.com",
    "cloudflare.net",
    "fastly.net",
    "azurewebsites.net",
    "herokuapp.com",
    "appspot.com",
)

LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class Violations:
    def __init__(self):
        self.items = []

    def add(self, where, message):
        self.items.append("%s: %s" % (where, message))

    def __bool__(self):
        return bool(self.items)


def read_csv(path, required, violations):
    if not os.path.exists(path):
        violations.add(path, "missing")
        return []
    with open(path, newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        for name in required:
            if name not in fields:
                violations.add(path, "missing column %r" % name)
                return []
        rows = []
        for line, row in enumerate(reader, start=2):
            row = {k: (v or "").strip() for k, v in row.items() if k}
            row["_where"] = "%s:%d" % (os.path.basename(path), line)
            rows.append(row)
    return rows


def normalize_host(raw, where, violations):
    host = raw.lower()
    if host != raw:
        violations.add(where, "host %r is not lowercase" % raw)
    if "://" in host or "/" in host or ":" in host or "@" in host:
        violations.add(where, "host %r carries scheme, path or port" % raw)
        return None
    if host.startswith(".") or host.endswith("."):
        violations.add(where, "host %r has a leading or trailing dot" % raw)
        return None
    labels = host.split(".")
    if len(labels) < 2:
        violations.add(where, "host %r has fewer than two labels" % raw)
        return None
    for label in labels:
        if not LABEL.match(label):
            violations.add(where, "host %r has an invalid label %r" % (raw, label))
            return None
    return host


def parse_categories(raw, where, violations):
    if not raw:
        violations.add(where, "no category")
        return 0
    bits = 0
    for name in raw.split("|"):
        name = name.strip().upper()
        if name not in CATEGORIES:
            violations.add(where, "unknown category %r" % name)
            return 0
        bits |= CATEGORIES[name]
    return bits


def check_categories_header(path, violations):
    if not os.path.exists(path):
        violations.add(path, "missing")
        return
    found = {}
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            match = re.match(r"^#define\s+TS_CAT_([A-Z]+)\s+\(1u << (\d+)\)", line)
            if match:
                found[match.group(1)] = 1 << int(match.group(2))
    if found != CATEGORIES:
        violations.add(path, "category bits %r differ from the generator" % (found,))


def load_seed(seed_dir, violations):
    sources = read_csv(
        os.path.join(seed_dir, "sources.csv"),
        ("name", "version", "url", "retrieved_at", "license"),
        violations,
    )
    owners = read_csv(
        os.path.join(seed_dir, "owners.csv"), ("name", "cert_sha256", "cert_status"), violations
    )
    trackers = read_csv(
        os.path.join(seed_dir, "trackers.csv"), ("name", "owner", "source"), violations
    )
    hosts = read_csv(
        os.path.join(seed_dir, "hosts.csv"),
        ("host", "match_type", "categories", "tracker", "source"),
        violations,
    )
    markers_path = os.path.join(seed_dir, "markers.csv")
    markers = read_csv(markers_path, ("kind", "value", "tracker", "source"), violations) \
        if os.path.exists(markers_path) else []
    dex_path = os.path.join(seed_dir, "dex_markers.csv")
    dex = read_csv(dex_path, ("prefix", "tracker", "source"), violations) \
        if os.path.exists(dex_path) else []
    return sources, owners, trackers, hosts, markers, dex


def validate(sources, owners, trackers, hosts, markers, dex, violations):
    if not sources:
        violations.add("provenance", "no source rows: the database would ship unattributed")

    source_names = set()
    for row in sources:
        for column in ("name", "version", "url", "retrieved_at", "license"):
            if not row[column]:
                violations.add(row["_where"], "empty %s" % column)
        source_names.add(row["name"])

    owner_names = set()
    unpinned = []
    for row in owners:
        name = row["name"]
        if not name:
            violations.add(row["_where"], "empty owner name")
            continue
        if name in owner_names:
            violations.add(row["_where"], "duplicate owner %r" % name)
        owner_names.add(name)
        status = row["cert_status"]
        digest = row["cert_sha256"]
        if status not in ("verified", "unknown"):
            violations.add(row["_where"], "owner %r has cert_status %r" % (name, status))
        elif status == "verified":
            if not HEX64.match(digest):
                violations.add(
                    row["_where"], "owner %r claims a verified certificate but has no sha256" % name
                )
        else:
            if digest:
                violations.add(
                    row["_where"], "owner %r is 'unknown' but carries a certificate digest" % name
                )
            unpinned.append(name)

    tracker_names = set()
    for row in trackers:
        name = row["name"]
        if not name:
            violations.add(row["_where"], "empty tracker name")
            continue
        if name in tracker_names:
            violations.add(row["_where"], "duplicate tracker %r" % name)
        tracker_names.add(name)
        if not row["owner"]:
            violations.add(row["_where"], "tracker %r has no owner" % name)
        elif row["owner"] not in owner_names:
            violations.add(row["_where"], "tracker %r has unknown owner %r" % (name, row["owner"]))
        if not row["source"]:
            violations.add(row["_where"], "tracker %r has no source" % name)
        elif row["source"] not in source_names:
            violations.add(row["_where"], "tracker %r has unknown source %r" % (name, row["source"]))

    seen = {}
    rows = []
    for row in hosts:
        where = row["_where"]
        host = normalize_host(row["host"], where, violations)
        match_type = row["match_type"].upper()
        if match_type not in ("EXACT", "SUFFIX"):
            violations.add(where, "match_type %r is neither EXACT nor SUFFIX" % row["match_type"])
            continue
        if host is None:
            continue
        for shared in SHARED_INFRA:
            if host == shared or host.endswith("." + shared):
                if match_type == "SUFFIX":
                    violations.add(
                        where,
                        "SUFFIX on shared infrastructure %r; shared hosts must be EXACT" % host,
                    )
                break
        if host in seen:
            violations.add(where, "duplicate host %r, already at %s" % (host, seen[host]))
        seen[host] = where
        bits = parse_categories(row["categories"], where, violations)
        if not row["tracker"]:
            violations.add(where, "host %r has no tracker" % host)
        elif row["tracker"] not in tracker_names:
            violations.add(where, "host %r has unknown tracker %r" % (host, row["tracker"]))
        if not row["source"]:
            violations.add(where, "host %r has no source" % host)
        elif row["source"] not in source_names:
            violations.add(where, "host %r has unknown source %r" % (host, row["source"]))
        rows.append((host, match_type, bits, row["tracker"], row["source"]))

    marker_rows = []
    marker_seen = set()
    for row in markers:
        where = row["_where"]
        kind = row["kind"].upper()
        value = row["value"]
        if kind not in ("META_DATA", "COMPONENT_PREFIX"):
            violations.add(where, "kind %r is neither META_DATA nor COMPONENT_PREFIX" % row["kind"])
            continue
        if not value:
            violations.add(where, "empty marker value")
            continue
        if kind == "COMPONENT_PREFIX" and not value.endswith("."):
            violations.add(where, "component prefix %r must end with a dot" % value)
        if " " in value:
            violations.add(where, "marker %r contains a space" % value)
        if (kind, value) in marker_seen:
            violations.add(where, "duplicate marker %r" % value)
        marker_seen.add((kind, value))
        if not row["tracker"]:
            violations.add(where, "marker %r has no tracker" % value)
        elif row["tracker"] not in tracker_names:
            violations.add(where, "marker %r has unknown tracker %r" % (value, row["tracker"]))
        if not row["source"]:
            violations.add(where, "marker %r has no source" % value)
        elif row["source"] not in source_names:
            violations.add(where, "marker %r has unknown source %r" % (value, row["source"]))
        marker_rows.append((kind, value, row["tracker"], row["source"]))

    dex_rows = []
    for row in dex:
        tracker = row["tracker"]
        prefix = row["prefix"]
        where = row["_where"]
        if not prefix.startswith("L") or not prefix.endswith("/") and not prefix.endswith(";"):
            violations.add(where, "dex prefix %r must start with L and end with / or ;" % prefix)
            continue
        if tracker not in tracker_names:
            violations.add(where, "dex prefix %r has unknown tracker %r" % (prefix, tracker))
            continue
        if row["source"] not in source_names:
            violations.add(where, "unknown source %r" % row["source"])
            continue
        dex_rows.append((prefix, tracker, row["source"]))
    return rows, marker_rows, dex_rows, unpinned


def fingerprint(sources, owners, trackers, rows, marker_rows, dex_rows):
    digest = hashlib.sha256()
    for row in sorted(sources, key=lambda r: r["name"]):
        digest.update(("S|%s|%s\n" % (row["name"], row["version"])).encode())
    for row in sorted(owners, key=lambda r: r["name"]):
        digest.update(("O|%s|%s\n" % (row["name"], row["cert_status"])).encode())
    for row in sorted(trackers, key=lambda r: r["name"]):
        digest.update(("T|%s|%s\n" % (row["name"], row["owner"])).encode())
    for host, match_type, bits, tracker, _source in sorted(rows):
        digest.update(("H|%s|%s|%d|%s\n" % (host, match_type, bits, tracker)).encode())
    for kind, value, tracker, _source in sorted(marker_rows):
        digest.update(("M|%s|%s|%s\n" % (kind, value, tracker)).encode())
    return digest.hexdigest()[:16]


def build(schema_path, out_path, sources, owners, trackers, rows, marker_rows, dex_rows, version, unpinned,
        violations):
    if os.path.exists(out_path):
        os.unlink(out_path)
    connection = sqlite3.connect(out_path)
    try:
        with open(schema_path, encoding="utf-8") as stream:
            connection.executescript(stream.read())
        for row in sources:
            connection.execute(
                "INSERT INTO provenance(name, version, url, retrieved_at, license)"
                " VALUES(?, ?, ?, ?, ?)",
                (row["name"], row["version"], row["url"], row["retrieved_at"], row["license"]),
            )
        for row in owners:
            connection.execute(
                "INSERT INTO owner(name, cert_sha256, cert_status) VALUES(?, ?, ?)",
                (row["name"], row["cert_sha256"] or None, row["cert_status"]),
            )
        owner_id = {row[0]: row[1] for row in connection.execute("SELECT name, id FROM owner")}
        for row in trackers:
            connection.execute(
                "INSERT INTO tracker(name, owner_id, source) VALUES(?, ?, ?)",
                (row["name"], owner_id[row["owner"]], row["source"]),
            )
        tracker_row = {}
        for name, tracker_id, owner in connection.execute(
            "SELECT name, id, owner_id FROM tracker"
        ):
            tracker_row[name] = (tracker_id, owner)
        for host, match_type, bits, tracker, source in rows:
            tracker_id, tracker_owner = tracker_row[tracker]
            connection.execute(
                "INSERT INTO signature(host, match_type, categories, owner_id, tracker_id, source)"
                " VALUES(?, ?, ?, ?, ?, ?)",
                (host, match_type, bits, tracker_owner, tracker_id, source),
            )
        for prefix, tracker, source in dex_rows:
            connection.execute(
                "INSERT INTO dex_marker(prefix, tracker_id, source) VALUES(?, ?, ?)",
                (prefix, tracker_row[tracker][0], source),
            )
        for kind, value, tracker, source in marker_rows:
            connection.execute(
                "INSERT INTO manifest_marker(kind, value, tracker_id, source) VALUES(?, ?, ?, ?)",
                (kind, value, tracker_row[tracker][0], source),
            )
        meta = {
            "format": "1",
            "version": version,
            "categories": "advertising=1,analytics=2,social=4,crash=8,push=16,fingerprint=32,cdn=64",
            "mask_balanced": str(BALANCED),
            "mask_strict": str(BLOCKABLE),
            "owners_unpinned": str(len(unpinned)),
            "counts": "provenance=%d,owner=%d,tracker=%d,signature=%d,marker=%d"
            % (len(sources), len(owners), len(trackers), len(rows), len(marker_rows)),
        }
        connection.executemany(
            "INSERT INTO db_meta(key, value) VALUES(?, ?)", sorted(meta.items())
        )
        connection.commit()
        result = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            violations.add(out_path, "integrity_check said %r" % result)
    finally:
        connection.close()


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", default=os.path.join(root, "tracker-db", "seed"))
    parser.add_argument("--schema", default=os.path.join(root, "tracker-db", "schema.sql"))
    parser.add_argument("--categories", default=os.path.join(root, "tracker-db", "categories.h"))
    parser.add_argument("--out", default=os.path.join(root, "tracker-db", "trackers.sqlite"))
    parser.add_argument("--check", action="store_true", help="validate only, write nothing")
    args = parser.parse_args()

    violations = Violations()
    check_categories_header(args.categories, violations)
    sources, owners, trackers, hosts, markers, dex = load_seed(args.seed, violations)
    rows, marker_rows, dex_rows, unpinned = validate(
        sources, owners, trackers, hosts, markers, dex, violations
    )

    if violations:
        for item in violations.items:
            print("violation: " + item, file=sys.stderr)
        print("%d violation(s); database not written" % len(violations.items), file=sys.stderr)
        return 1

    version = fingerprint(sources, owners, trackers, rows, marker_rows, dex_rows)
    if not args.check:
        build(
            args.schema,
            args.out,
            sources,
            owners,
            trackers,
            rows,
            marker_rows,
            dex_rows,
            version,
            unpinned,
            violations,
        )
        if violations:
            for item in violations.items:
                print("violation: " + item, file=sys.stderr)
            return 1

    print("version   %s" % version)
    print("provenance %d, owner %d (%d unpinned), tracker %d, signature %d, marker %d"
          % (len(sources), len(owners), len(unpinned), len(trackers), len(rows), len(marker_rows)))
    print("balanced 0x%02x, strict 0x%02x (cdn excluded)" % (BALANCED, BLOCKABLE))
    if unpinned:
        print("note: %d owner(s) without a pinned certificate, first-party exemption"
              " stays third-party for them" % len(unpinned))
    if not args.check:
        print("wrote     %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
