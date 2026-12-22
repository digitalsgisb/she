# Red Tag / Safety genba

Open **Safety → Red Tag · Safety genba** to record the Tuesday committee inspection. Inspections can also be saved on other dates. Each finding has a date, section, machine/equipment, hazard, before picture, type of stop, rank, recommendation, PIC, status, and the signed-in issuer. New findings use STOP 1–6 and A/B/C dropdowns with the supplied hazard and risk descriptions. Section and PIC are linked dropdowns; the initial section/PIC mapping follows the supplied 17 pairs. Historical findings retain their saved classifications. IDs use RTyyMM-001 and increment per month within SHE Digital. This is a separate sequence from the old AppSheet sheet.

## Set up committee and PIC accounts

1. In **User Management**, create each account. For a PIC who only follows up red tags, choose **Red Tag PIC** and tick their PIC names (see Red Tag PIC accounts below).
2. Give committee members the **Safety Committee** role. Workspace tools are shared by all accounts; no feature checkboxes are needed.
3. In **Red Tag → Red tag lists → Sections & PICs**, check that each section/PIC name is linked to the right login account. Names ticked in User Management already show here. Unlinked PIC names can still be recorded, but no account receives that finding until linked.
4. Share the same deployed SHE Digital URL with each PIC. They can install it to their phone's Home Screen using the existing installation instructions. PICs open **My Red Tag Actions** from Home or More.

The initial section/PIC list contains all 17 pairs supplied, across 10 sections. Executives and Admins can add, rename, or remove section and PIC names. Editing names preserves the original text on historical findings. Changing the account for an unchanged section/PIC pair reassigns unresolved findings for that pair. Removing or renaming a pair leaves existing assigned findings with their current owner; create the desired current mapping before recording new findings. Closed/resolved findings retain their assignee.

**Red tag lists** (Overview header, desktop, Executives and Admins) has three tabs: **Sections & PICs** (each PIC's login account is chosen beside their name), **Type of stop** and **Rank**. Each list can be added to, renamed, reordered and trimmed; the order is the dropdown order. Type of stop and Rank start as STOP 1–6 + 5S and A, B, C + 5S. Red tags already saved keep the values they were saved with, and Edit details shows a value that is no longer listed as “(current)”.

**Evidence:** each red tag takes up to 5 photos and one video of 30 seconds or less (MP4, MOV or WebM, up to 25 MB), before and after. The first before photo is the cover and the printed photo.

## Simple phone workflow for PICs

Safety Committee members get an action-focused Home and Red Tag screen with local status filters. New findings follow three steps: **Where**, **What happened**, and **Next action**. Back navigation retains answers and the selected photo; required fields are checked before moving forward. Committee screens hide printing, spreadsheet export, and print confirmation controls.

PICs see their pending assigned findings across dates, with an optional **Show completed** switch. The inbox refreshes every 15 seconds while visible. Open a finding, read the hazard/recommendation and before picture, describe what was fixed, then use **Take a photo** or **Choose from gallery**. Send it with **Send to SHE for verification**. **Save progress for later** keeps the finding in progress without requiring an after photo. Completed submissions require an after photo. The original and after images remain separate in the action history.

Phone JPEG, PNG and WebP originals up to 30 MB are resized to at most 1,600 pixels on the longest side and compressed as needed before sending. Stored pictures are limited to 2 MB. Unsupported photo formats need conversion or a fresh JPEG camera photo. Notes and optimized after photos are saved as a draft on the current device when local storage is available; successful sending clears the draft. Drafts are separated by account and finding. A failed send retains the composer and photo so the PIC can retry. Submissions require an internet connection; this is not an offline upload queue. The inbox updates inside the app; no email or operating-system push notifications are sent.

The workflow is **Open → In progress → Action taken · awaiting review → Resolved / Closed**. Only Executives/Admins can verify and resolve/close. Regular users can update their own or assigned findings. My Red Tag Actions lists assigned findings. All accounts can read genba findings and create new ones; only Executives/Admins can change section/PIC settings or verify completed actions. All writes require an authenticated session and CSRF token, with revision checks for conflicting updates.

## Red Tag overview

**Red Tag → Overview** shows a month calendar next to the follow-up list, the same layout as patrol tracking. Each red tag is a tick on its date: amber is Open, blue is In progress or waiting for SHE to verify, green is Resolved/Closed. The list shows every open tag, newest first, grouped by month. Select a day to see all of that day's tags and how many are still open. Phones show the list without the calendar. The header has **New red tag**; Executives on desktop also get **Dashboard** and **Sections & PICs** there. Printing is not on the Overview: it has its own tab.

The Red Tag tabs are **Overview**, **Findings** (open and in-progress tags from any date), **History** (Resolved and Closed tags only, with **Export CSV**), **Monthly status**, **Print** and **Assigned to me**. Assigned to me is a PIC's list; Executives and Admins see it only when a PIC name in Sections & PICs is linked to their account.

Findings, History and Assigned to me are grouped by month, then section. Filter them by **month** and **section**, and by **status** outside History. On phones the pickers stay pinned while scrolling and each tag is one tappable row.

Tags imported from AppSheet carry a dashed **AppSheet** stamp on their card, in the Findings and History tables, and at the top of their detail panel (with the last sync time).

## Returning a red tag

If an update is not right, an Executive or Admin opens the tag and chooses **Return**, then says what needs to be corrected. The tag becomes **Open** again, shows as **Returned** in the lists, and shows the reason to the PIC in the app and on the QR page until their next update. The earlier update and photos stay in the history. Any tag that is not Open can be returned, including closed ones. No phone notification is sent.

## PIC update from the QR (no sign-in)

The QR on each printed tag opens that tag's own page at `/tag/<id>/<code>`, with no sign-in. The PIC sees the hazard, before photo and history, writes what was done, adds an after photo (camera or gallery) and their name, then chooses **Close red tag** or **Save as in progress**. Sending the after photo closes the tag straight away; no SHE verification step. The update appears in the tag's history as `<name> (via QR)`. In the app, an assigned PIC closes a tag the same way: **Close red tag** with an after photo. Executives and Admins can still close or resolve any tag, with or without a photo, and can reopen one by setting it back to Open.

The code in the link is signed with a key stored in the SHE database, so a link opens only its own tag and other tag numbers can't be guessed. Anyone holding the printed tag can close it with a photo, so SHE should review the after photos in the tag history. Tags printed before this change have the old QR, which asks for sign-in. When this version first starts, every still-open tag printed up to the end of 4 Dec 2026 goes back into the Print queue once, so it can be reprinted with the no-sign-in link. Updates from one network are limited to 30 per 10 minutes.

## Print and Google Sheets export

Printing has its own tab, **Red Tag → Print** (desktop only, not shown to Safety Committee accounts). It opens on **Not printed yet**: every open or in-progress tag that has never been printed, oldest first, all ticked. Untick any to skip, then **Print N tags**. Beside the queue, **Reprint a day** prints every tag found on a date and **Reprint one tag** finds a tag by its ID. The sheet opens in a popup inside SHE Digital; pressing **Print / Save PDF** there marks those tags as printed (with the date and who printed), so they leave the queue. Reprinting is always allowed and just updates the printed date. Standard tags match the old attachment size: approximately **94 × 85 mm**, with **six tags per A4 sheet (two columns by three rows)** and 8 mm page margins. Each tag has the before photo on the left, its QR and key details on the right, Issue/Action text below, a physical red-tag number blank, and a staple footer. Print at **100% / actual size**, with browser headers and footers disabled. Long descriptions wrap and may expand a card instead of being truncated.

**Export CSV** (on the History tab) downloads the closed red tags as CSV, with column names matching the existing red-tag terminology. In Google Sheets, use **File → Import → Upload → Insert new sheet(s)**. Keep the native export in a separate tab; the old Apps Script has positional photo columns, and its print routine expects Drive picture paths. Photos remain authenticated inside SHE Digital and are not copied to Drive or included as public image URLs in the CSV. The original Apps Script remains unchanged. CSV imports do not sync later status or photo changes; export again when needed. Native printing includes the photos directly. Each printed finding also includes a locally generated QR that opens that tag's no-sign-in page (see above). Set `SHE_PUBLIC_URL` to the public app address before printing; it defaults to `https://she.sugidigital.org`.

## Roles and existing installations

All accounts share workspace features; per-account feature selections are no longer used. Roles still control privileged actions. Administrators and Executives can open dashboards. Executives can manage User and Red Tag PIC accounts, and Admins manage all accounts, including Safety Committee.

**Edit** in User Management corrects a username or name; the password stays the same. **Delete** removes an account: it can no longer sign in, its username is free again, and its PIC names and open red tags are unlinked. Past patrols, red tags and reports keep the person's name. Deleting cannot be undone; use **Inactive** for a temporary stop. You cannot delete your own account, and Executives can delete User and Red Tag PIC accounts only.

### Red Tag PIC accounts

A Red Tag PIC account only follows up red tags. It opens on **My red tags**; the other pages are **History** and My Account.

- **Setup:** in User Management, choose the role and tick the person's PIC names. The sections of those names become their list. A name belongs to one account; to move it, change it in Red tag lists first.
- **List:** **Assigned to you** (tags in their own PIC names) comes first, then **Others in your section**. It holds open and in-progress tags only.
- **History:** the closed tags of their sections (newest 500), read-only, grouped by month and section with their own first in each section.
- **AppSheet tags** are matched by section, even when the PIC name is wrong or missing. Old section spellings count as the listed section, and a tag naming several PICs (Abu/Nagen) is on top for each of them. A tag with no section is not shown to any PIC; an Executive can set it with Edit details.
- **Follow-up:** they can save progress, or close a tag with a note and an after photo, on any open tag in their sections. They cannot reopen, create, edit, delete, print or export.
- The server enforces this: tags from other sections return 404 and every other module returns 403. Flood emergency pop-ups still reach them.

### Safety Committee accounts

Safety Committee accounts focus on Red Tag and Air Leak. Setting the role in User Management takes effect on their next page load.

- **Sidebar and More:** Home, Red Tag, Air Leak and My Account. Other modules are hidden, and the server refuses their APIs (403).
- **Red Tag tabs:** Overview, Findings, History and Monthly status. Assigned to me appears only when a PIC name is linked to their account. Print, Dashboard, Red tag lists, Edit details and Delete stay with Executives.
- **Air Leak:** report a leak (the work order is issued automatically), Current Active, History, and each report's follow-up page with the work order's before and after photos. They can open Air Leak reports only, and read work orders only when they were raised from an Air Leak report.
- **Phone bottom bar** follows the module: in Red Tag (and on Home and My Account) it is Overview · New · Findings · More; in Air Leak it is Overview · Report · Active · More.
- Flood emergency pop-ups still reach them.

Database migration runs automatically on application startup. Findings, photo evidence, PIC assignments, and action history live in the existing SQLite database volume. Back up the database before upgrading. Deploy with the normal rebuild command:

```sh
docker compose up -d --build --force-recreate
```

Validate the deployment by linking a test PIC account, submitting a finding, uploading an after photo from that phone, and verifying it from an Executive account.

## Migrating from AppSheet

The old AppSheet app's records (Google Sheet tab **Main**) are imported into SHE Digital with their AppSheet Red Tag IDs, photos and closing remarks. While the team switches over, SHE keeps importing new and changed AppSheet rows.

1. In the Google Sheet, use **File → Share → Publish to web**, choose the **Main** tab and **Comma-separated values (.csv)**, and copy the link.
2. In Google Drive, download the AppSheet app's `Main_Images` folder and unzip it on the AI PC. Copy it into the data volume:
   ```sh
   docker compose exec safety-digital mkdir -p /data/appsheet
   docker cp Main_Images safety-digital:/data/appsheet/
   ```
3. Add `SHE_APPSHEET_CSV_URL=<the link>` to `.env` and redeploy. Check first without writing anything:
   ```sh
   docker compose exec safety-digital python backend/appsheet_redtag.py --dry-run
   ```
   Then let the server run the import. It runs at startup and every `SHE_APPSHEET_SYNC_MINUTES` (default 10). Results with changes, ID clashes or errors appear in `docker compose logs safety-digital`. To run it immediately, use the same command without `--dry-run`.

What the import does:

- **Matching:** each row is matched on its Record Key, or on its Red Tag ID for old rows without a Record Key. Re-running the import never duplicates a finding.
- **Changed rows:** if a row changes in AppSheet, the SHE finding is updated (AppSheet wins) and the change is added to its history. Its status changes only when the status itself changed in AppSheet, so an update or closing made in SHE is not undone by another edit to the row. A finding deleted in SHE is not imported again.
- **Sections and PICs:** section variants are merged into SHE's sections: Floor Carpet 1&2 / 3&4 → Floor Carpet, Roll Making 1/2 → Roll Making, Raw mat Store → Raw Material Store. `Yusop` becomes Yusof. A combined PIC such as `Abu/Nagen` is kept as typed and assigned to the first name's linked account.
- **Blank fields** become `Not recorded`. Rows with no Date Open are empty AppSheet shells and are skipped.
- **Classifications:** Type of Stop becomes `STOP 1`–`STOP 6` or `5S`. Rank becomes `A`/`B`/`C` or `5S`.
- **Status:** Close → Closed, Open → Open, In Progress → In progress. A blank status is Closed when the row has a close date or after picture, and Open otherwise.
- **History:** the before picture becomes the finding photo. Remarks, Date Close and After Picture become the closing action in the history. **Printed?** = TRUE marks the finding printed on its Printed Date.
- **Issued by** shows `AppSheet`. The imported records are owned by the first administrator account.
- **Missing photos:** a photo not found in `Main_Images` gets a grey placeholder. Copy a newer `Main_Images` folder and the next sync fills it in.
- **ID clashes:** an AppSheet ID already used by a finding created in SHE is reported and skipped. SHE's own numbering continues after the highest imported number for the month. To avoid clashes, stop creating tags in AppSheet once the team starts creating them in SHE.

When everyone uses SHE Digital, remove `SHE_APPSHEET_CSV_URL` from `.env`, redeploy, and unpublish the sheet. Tests: `python tests/run_tests.py test_redtag_appsheet`.

Backend checks: `python -m unittest -v test_server test_reporting.ReportingTests test_redtag.GenbaTests`. The new genba tests use an in-memory HTTP transport to test authenticated routes without external network access. The browser QA script covers desktop/mobile form submission, restricted PIC navigation, camera/gallery controls, image optimization, and a failed-send retry.

Browser checks: install Playwright for development, then run `node test_genba_ui.cjs`. Optional `SHE_QA_BROWSER` selects an installed Chrome/Chromium executable; `SHE_QA_PYTHON` selects Python and `SHE_QA_PLAYWRIGHT` selects the Playwright package. Screenshots are written to the ignored `.qa-temp` directory. Production runs without these development dependencies. The PIC inbox shows the latest 500 assigned findings.

## Edit red tag details (Executives)

Executives and Admins see **Edit details** in a red tag's pop-up. They can correct the date, section, PIC, machine, type of stop, rank, hazard and recommendation. The tag ID, photos and status stay the same, and the action history records who changed what. Moving a tag to another section or PIC re-links it to that PIC's account. For a tag imported from AppSheet, a later change to the same record in AppSheet replaces these edits at the next sync.

## SSFM Finding Status board

The morning-market board leads the Red Tag Dashboard and also has its own **Monthly status** tab under Red Tag. It follows the safety team's Excel sheet: open and closed red tags per section, then the DD, GEMBA date, Section, OPEN and CLOSE rows. Click a section to list its red tags and open any of them.

Gemba runs every Tuesday. **DD (due date) is the same gemba next month**: findings from the 1st Tuesday are due on the 1st Tuesday of the next month, the 2nd on the 2nd, and so on. A 5th Tuesday falls back to the next month's last Tuesday. For example, 1/12/2026 is due 5/1/2027 and 29/12/2026 is due 26/1/2027. A section is marked past due when it still has open red tags after the DD of its earliest gemba.

## Executive statistics

The main Dashboard has concise Red Tag and Environmental totals. Detailed statistics have their own routes under the automatically expanding Dashboards menu: Patrol Dashboard, Red Tag Dashboard, and Environmental Dashboard. The main dashboard has summaries for all three. Forms and action pages remain separate. Statistical endpoints are restricted to Executives/Admins with access to the relevant module. Regular committee users and PICs do not receive these chart datasets. Charts use the month, year, or all-date selection; statuses are current statuses of findings recorded during that period, not counts of closure events during the period. The backlog always covers all dates. All-date activity charts show the 12 months ending at the selected trend month. No data produces an empty chart and no invented completion percentage.

Run statistics checks with `python -m unittest test_statistics.StatisticsTests` and `node test_statistics_ui.cjs` (using the same optional Playwright/browser/Python variables as genba UI tests). Browser fixtures are synthetic test data and are not inserted into the production database.

## Delete a red tag

Executives and Administrators can open a finding and choose **Delete red tag**. The confirmation names the finding and section. Deletion permanently removes the finding, its before/after photos, and its action history. It disappears from lists, print/export output, and statistics; its existing QR link returns finding not found. Regular Users and Safety Committee accounts cannot delete findings.

A changed finding must be reloaded before deletion. Deleted tag numbers and submission keys are reserved in a small deletion record (including who deleted it and when), so printed references are never assigned to a new finding and an old submission retry cannot recreate a deleted tag.
