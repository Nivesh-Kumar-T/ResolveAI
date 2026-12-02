# First commit and GitHub push

Run the commands yourself in PowerShell from the ResolveAI folder. This workspace already has an empty local repository on `main` and an `origin` entry. Start by checking the configured destination before your first push.

## 1. Install Git and set your identity

```powershell
git --version
```

If Git is missing, install Git for Windows and reopen PowerShell. Then repeat `git --version` to confirm that the shell can find it. [Git for Windows installation](https://git-scm.com/install/win)

```powershell
winget install --id Git.Git -e --source winget
```

```powershell
Set-Location -LiteralPath 'C:\Users\Nivesh Kumar\ResolveAI'
git config --local user.name "Your Name"
git config --local user.email "YOUR_GITHUB_VERIFIED_OR_NOREPLY_EMAIL"
git config --get user.name
git config --get user.email
```

`Set-Location` opens the project folder in the current shell. Replace the sample identity values. `git config --local` writes the author identity for this repository. `git config --get` reads the effective values. Use your verified GitHub email for attribution or copy the exact GitHub-provided noreply address from your account email settings for privacy. Use `--global` in place of `--local` if you want to set defaults for all repositories on your machine. The author identity is written into commits. Authentication is handled separately during the push. [GitHub commit email settings](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address)

For a fresh folder without a repository, run `git init -b main` from that folder before the local identity commands. It creates `.git` and selects `main` as the branch for the first commit. In this workspace, `git branch --show-current` should already print `main`. The first commit gives that branch a commit to point to. [Git initialization reference](https://git-scm.com/docs/git-init)

## 2. Create or identify the empty GitHub repository

1. Sign in to GitHub and use the **+** menu to choose **New repository**.
2. Choose your account as owner and enter `ResolveAI`.
3. Choose **Public** if anyone should be able to see the project, or **Private** if you want access limited to authorized users.
4. Leave README, .gitignore and license initialization off so your own local commit starts the history. Click **Create repository** and copy the HTTPS or SSH URL from the setup page.

If the existing `origin` already points to your intended empty repository, reuse it. An existing repository with commits needs a separate history decision before a first push. [GitHub repository visibility](https://docs.github.com/en/repositories/creating-and-managing-repositories/about-repositories) · [GitHub first-push guide](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github?platform=windows)

- **HTTPS** works with Git Credential Manager on Windows, which can prompt you to sign in through your browser. When using a token-based password prompt, enter a suitably scoped personal access token. Keep it out of the remote URL and shell commands. [GitHub credential caching](https://docs.github.com/en/get-started/git-basics/caching-your-github-credentials-in-git?platform=windows)
- **SSH** uses a key pair. Add the public key to GitHub and keep the private key on your computer. Once configured, run `ssh -T git@github.com` to check authentication and confirm the reported account. Use the SSH URL as `origin`. [GitHub SSH setup](https://docs.github.com/en/authentication/connecting-to-github-with-ssh)

## 3. Check or configure origin

```powershell
git branch --show-current
git remote -v
```

`git branch --show-current` displays the current branch. `git remote -v` lists fetch and push destinations. Compare both `origin` rows with the URL you copied. If a separately configured push URL points elsewhere, correct it with `git remote set-url --push origin $resolveAiRemote` using the variable below.

```powershell
$resolveAiRemote = Read-Host 'Paste your ResolveAI repository URL'
```

`Read-Host` stores the URL you paste for this PowerShell session. Run the matching command only if a change is needed.

```powershell
# If origin is absent, register the URL under the name origin.
git remote add origin $resolveAiRemote
# If origin exists and points somewhere else, update its URL.
git remote set-url origin $resolveAiRemote
```

Run `git remote -v` again after a change and confirm that both destinations identify your intended repository. If you are unsure whether the destination is empty, run `git ls-remote origin`. It queries the remote refs. A successful command with no refs is expected for a new empty repository. [Git remote reference](https://git-scm.com/docs/git-remote)

## 4. Stage, review, commit and push

```powershell
git status --short --branch
git diff
git add -- .gitignore AGENTS.md README.md docs/architecture.md docs/roadmap.md docs/git-guide.md
git diff --cached --check
git diff --cached --stat
git diff --cached
```

| Command | What it does |
| --- | --- |
| `git status --short --branch` | Shows the branch and marks untracked files with `??`. |
| `git diff` | Shows unstaged changes to tracked files. It can be empty when every file is new. |
| `git add -- …` | Copies the current contents of the six named files into the staging area. |
| `git diff --cached --check` | Checks the staged changes for whitespace errors. |
| `git diff --cached --stat` | Lists the staged files and change counts. |
| `git diff --cached` | Displays the content that the first commit will capture. |

Review the staged content before committing. Keep API keys, personal access tokens, private SSH keys, local `.env` files, raw or large datasets, model weights, caches, database files and generated outputs out of Git. An ignore rule leaves already tracked files under version control. [Git ignore reference](https://git-scm.com/docs/gitignore)

```powershell
git commit -m "docs: establish ResolveAI project foundation"
git push -u origin main
```

`git commit` records the staged snapshot in your local history. `git push` sends that commit to `origin` on `main`. The `-u` flag sets the upstream so future pushes from `main` can use `git push`. If the push is rejected, read the error and check authentication, the destination URL and whether the remote already contains commits. Preserve any existing remote history.

## 5. Verify the result

```powershell
git status --short --branch
git log -1 --oneline
git rev-parse HEAD
git ls-remote --heads origin refs/heads/main
```

`git status` should show `main` tracking `origin/main` and no pending changes. `git log` shows the latest local commit and its message. `git rev-parse HEAD` prints its full ID. `git ls-remote` asks GitHub for the current ID of its `main` branch. Compare the IDs and refresh your GitHub repository page on `main`. The README, six files and commit message should be visible in the repository.

## Where Git stores your work

| Place | What lives there |
| --- | --- |
| Working directory | The files you edit in the ResolveAI folder. |
| Staging area (index) | The exact file contents selected for the next commit. |
| Local repository | The history on your computer inside `.git`. |
| Remote repository | The separate history hosted on GitHub. |

The same Git commands work in Git Bash and other Bash shells. For the URL prompt, enter `read -r -p 'Paste your ResolveAI repository URL: ' resolveAiRemote` and pass `"$resolveAiRemote"` to the remote command.
