# GitHub Actions for ResolveAI

GitHub Actions is GitHub's hosted automation service. A workflow is a YAML file under `.github/workflows/`. A workflow includes jobs, each job runs on a runner (in this project a temporary Ubuntu virtual machine), and steps execute commands or reusable actions. On each push to `main` or pull request, `ci.yml` runs Python lint, type checks, tests against PostgreSQL/Redis, deterministic evaluation regression, TypeScript lint and type checks, frontend production build, dependency scans and actual Docker deployment/browser smoke checks. A failure becomes a status check visible on the commit or pull request. The Python lint gate covers syntax and undefined-name correctness across source and tests; the type gate covers the typed configuration, contracts, validation, feature and deployment modules. Existing dynamically typed application modules remain covered by tests and lint. The normal workflow never needs a cloud LLM or real LLM API key.

## First push and checking the results

1. Commit the module and push to `main` using the exact commands in the module report.
2. Open your repository in GitHub and select the **Actions** tab. If GitHub displays an enable-workflows button, enable Actions for the repository.
3. Select **ResolveAI CI** in the left sidebar. Click the run for your commit. Each job has a status indicator.
4. If a job fails, click its name, then expand the failed step. Read the first meaningful error and its file or dependency name. Fix that error locally, execute the relevant command, then commit and push again. GitHub starts a new run. You can use **Re-run failed jobs** for transient failures.
5. Return to the repository's **Code** tab and confirm that the latest commit is the one you pushed. The check indicator beside that commit links to its results.

Only the repository owner performs these actions. Regular CI installs the pinned lockfiles and uses disposable fixture credentials. The scanner intentionally returns a failing check for known Python advisories or high/critical Node advisories. Moderate Node findings remain visible in logs. A red vulnerability check requires dependency review even when all application tests pass.

### Latest local dependency scan (December 22, 2026)

The initial scan identified vulnerabilities in older Torch, Sentence Transformers and Transformers dependencies. The lockfile now pins CPU Torch 2.13.0, Sentence Transformers 5.6.0 and Transformers 5.25.0, including the fix for the subsequently reported Transformers model-pin advisory. The pinned embedding and reranking checkpoints still load and execute on CPU. The latest Node audit reported zero vulnerabilities. The Python audit reports one outstanding advisory in the transitive Pillow 13.0.0 dependency, CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9, without a published fix version in the advisory database. It concerns ImageMath integer arithmetic on crafted TIFF image data; ResolveAI does not expose this operation or accept TIFF documents. The strict audit remains enabled and will report failure while this advisory is outstanding. Review the scanner output before selecting required checks or exposing a production instance. Update the lockfile and repeat the model and deployment checks when an upstream fix becomes available. [Transformers advisory](https://nvd.nist.gov/vuln/detail/cve-2026-145808), [Pillow advisory](https://bugzilla.redhat.com/show_bug.cgi?id=CVE-2026-137940), [Pillow release information](https://pypi.org/project/Pillow/).

## Optional real LLM evaluation

The second workflow is manual only. A normal push will never launch it. It requires an explicitly authorized budget, runs only on `main`, caps the total token reservation at 100,000, the estimated cost at USD 1, uses one concurrent request and evaluates two held-out cases. Budget enforcement depends on accurate provider pricing and token reservations; actual provider billing should also be capped through provider account limits. The runner builds the private testbed and generates data, so allow CPU time and storage. Only aggregate results are uploaded; raw telemetry, labels and predictions remain outside GitHub artifacts.

To enable this workflow yourself, open **Settings → Environments → New environment**, name it `llm-benchmark`, and configure the following environment secret and variables. Add required reviewers if your GitHub plan supports them. A secret is an encrypted value that workflows receive at runtime; never include it in YAML or logs.

| Type | Name | Value |
| --- | --- | --- |
| Secret | `RAG_CLOUD_API_KEY` | Your authorized provider key |
| Variable | `RAG_CLOUD_MODEL` | Exact model identifier |
| Variable | `RAG_CLOUD_URL` | Approved OpenAI-compatible provider base URL |
| Variable | `LLM_INPUT_PRICE_PER_MILLION` | Current USD input price |
| Variable | `LLM_OUTPUT_PRICE_PER_MILLION` | Current USD output price |

Then choose **Actions → Optional real LLM evaluation → Run workflow**, select `main`, enter the spending and token limits, explicitly confirm spending and click **Run workflow** only if you want paid evaluation. Your local Ollama Qwen can continue to be used independently, without those secrets. The workflow cannot access the Ollama model on your personal computer from a hosted runner.

## Pull requests and protecting the main branch

A pull request is a proposed merge from a feature branch into `main`. After the first successful CI run, you can create a branch locally, commit changes there, push it and open a pull request in GitHub:

```powershell
git switch -c feature/example
# Edit and test the change, then stage the named files.
git add README.md
git commit -m "docs: update project instructions"
git push -u origin feature/example
```

On GitHub select **Compare & pull request**, choose `main` as the base branch, review **Files changed**, and inspect the **Checks** tab before merging. Once the initial CI jobs have appeared on the repository, open **Settings → Rules → Rulesets** (or **Branches → Branch protection rules** depending on the repository UI). Add a rule for `main`, require a pull request and require these checks: `Python quality and integration`, `TypeScript quality and build`, `Dependency vulnerability scans`, `Docker images and deployment smoke`. Restrict force pushes and deletion. Enable the rule once it matches your solo workflow and the check requirements you can satisfy. GitHub plan and repository visibility determine which protections are available.

Official references: [GitHub workflows](https://docs.github.com/en/actions/concepts/workflows-and-actions/workflows), [workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax), [protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches), [secure workflow usage](https://docs.github.com/en/actions/reference/security/secure-use), [uv integration](https://docs.astral.sh/uv/guides/integration/github/).
