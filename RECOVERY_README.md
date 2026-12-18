# GitHub Data Recovery Scanner

This utility audits the public GitHub repository `calibration-ux/Dashboard` for
spreadsheet exports, backups, data files, historical files, and GitHub Actions
artifacts. It also tests public Google Sheets export endpoints linked in the
dashboard.

It does not bypass Google permissions or retrieve private Google Sheets.

## Requirements

- Python 3.10+
- `requests`

Install:

```powershell
py -m pip install -r requirements.txt
```

## Run

```powershell
py github_recovery.py
```

Optional GitHub token (recommended for API rate limits and authorized artifact
downloads):

```powershell
$env:GITHUB_TOKEN = "YOUR_GITHUB_TOKEN"
py github_recovery.py
```

Create a fine-grained token with read-only access to repository contents and
Actions metadata/artifacts, if applicable. Do not commit the token into Git.

The script writes results to `recovery_output/`:
- `recovery_report.json`
- `repository_files/`
- `workflow_artifacts/`
- `public_sheets/`

## Add it to your EXISTING calibration-ux/Dashboard repository

This package is intended to be added to the existing repository shown in your screenshot. Do not create a new repository and do not replace `index.html`, `favicon.png`, or `README.md`.

Upload these new files at the repository root while preserving the workflow folder path:

```text
Dashboard/
├── index.html                  (keep existing)
├── favicon.png                 (keep existing)
├── README.md                   (keep existing)
├── github_recovery.py          (new)
├── requirements.txt            (new)
├── RECOVERY_README.md           (new)
└── .github/
    └── workflows/
        └── recovery-scan.yml    (new)
```

## Add it to the GitHub repository

1. Download and extract this package.
2. In the `calibration-ux/Dashboard` repository, click **Add file → Upload files**.
3. Upload `github_recovery.py`, `requirements.txt`, and `RECOVERY_README.md`.
4. Commit to a new branch first, e.g. `add-github-recovery-tool`.
5. Review the changes, then create a Pull Request and merge it if appropriate.

Alternatively, from a local clone:

```powershell
git clone https://github.com/calibration-ux/Dashboard.git
cd Dashboard
# Copy github_recovery.py, requirements.txt and RECOVERY_README.md here
git checkout -b add-github-recovery-tool
git add github_recovery.py requirements.txt RECOVERY_README.md
git commit -m "Add GitHub data recovery scanner"
git push -u origin add-github-recovery-tool
```

Then open a Pull Request on GitHub.

## Security notes

- Never hardcode tokens in source files.
- Do not upload downloaded company data to a public repository.
- The script does not change the dashboard or modify/delete repository content.
- A GitHub token only grants GitHub permissions; it does not grant Google Drive
  permissions.

## Run automatically with GitHub Actions

The package also includes `.github/workflows/recovery-scan.yml`.
Upload that workflow file to the same path in your repository:

`.github/workflows/recovery-scan.yml`

After merging it, open **Actions → GitHub Data Recovery Audit → Run workflow**.
It also runs weekly. Results appear under the completed workflow run's
**Artifacts** section as `github-recovery-report`.

The workflow uses the repository-scoped `GITHUB_TOKEN` for GitHub API access.
It still cannot read private Google Sheets unless a separate authorized Google
access mechanism is configured.
