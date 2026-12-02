# Privacy Policy — Job-Auto Studio

**Effective Date:** December 2, 2026  
**Project Homepage:** https://github.com/adityaoryza/job-auto  
**Developer Contact:** oryza429@gmail.com

## 1. Local-First Architecture (Zero Developer Servers)
**Job-Auto Studio** is a standalone, local-first desktop workbench. All candidate profiles, resumes/CVs, job listings, notes, and application statuses are stored locally on your own computer (`%LOCALAPPDATA%\JobAutoStudio` on Windows). The developer does **not** operate any backend server and never collects, views, stores, or sells your personal data.

## 2. Optional Google Drive Cloud Sync (`drive.appdata`)
If you explicitly choose to enable **Google Drive Cloud Sync** by clicking **"Sign in with Google"**, Job-Auto Studio requests only the following non-sensitive Google OAuth scopes:
- `https://www.googleapis.com/auth/drive.appdata` — allows Job-Auto Studio to read, create, and update only its own private, hidden application data file (`jobauto-cloud-sync-v1.zip`) inside **your own Google Drive** `appDataFolder`. Job-Auto Studio **cannot** view, read, modify, or delete any other files in your Google Drive.
- `openid`, `userinfo.email`, `userinfo.profile` — used solely to display your connected Google account name and email inside the local app UI.

### How Google User Data Is Used & Stored
- Your synced snapshot (`jobauto-cloud-sync-v1.zip`) is transmitted directly from your device to Google Drive over HTTPS using OAuth 2.0 + PKCE (`S256`).
- OAuth access and refresh tokens are stored strictly locally on your computer (`cloud_auth.json`) and are never transmitted to any third party or included in exported backup ZIPs.
- You may disconnect at any time via **Disconnect** inside Job-Auto Studio or revoke access from your [Google Account Permissions](https://myaccount.google.com/permissions) page.

## 3. Google API Services User Data Policy
Job-Auto Studio's use and transfer of information received from Google APIs strictly adheres to the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the Limited Use requirements.

## 4. Contact
For privacy questions or deletion requests, please open an issue at https://github.com/adityaoryza/job-auto/issues or email `oryza429@gmail.com`.
