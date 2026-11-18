/*
 * Copyright (C) 2026 VoltageOS
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

#ifndef ANDROID_TRACKER_SHIELD_CATEGORIES_H
#define ANDROID_TRACKER_SHIELD_CATEGORIES_H

#define TS_CAT_ADVERTISING (1u << 0)
#define TS_CAT_ANALYTICS   (1u << 1)
#define TS_CAT_SOCIAL      (1u << 2)
#define TS_CAT_CRASH       (1u << 3)
#define TS_CAT_PUSH        (1u << 4)
#define TS_CAT_FINGERPRINT (1u << 5)
#define TS_CAT_CDN         (1u << 6)

#define TS_CAT_BLOCKABLE (TS_CAT_ADVERTISING | TS_CAT_ANALYTICS | TS_CAT_SOCIAL | \
                          TS_CAT_CRASH | TS_CAT_PUSH | TS_CAT_FINGERPRINT)

#endif
