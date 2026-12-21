import { expect, test, type Page } from "@playwright/test";

const pages = [
  ["/", "Overview"], ["/monitoring", "Live monitoring"], ["/incidents", "Incident investigation"],
  ["/topology", "Service topology"], ["/knowledge", "Knowledge base"], ["/assistant", "AI assistant"],
  ["/evaluation", "Model evaluation"], ["/demo", "Local demo control"],
];
const reviewer = process.env.PLAYWRIGHT_REVIEWER_TOKEN;
const demo = process.env.PLAYWRIGHT_DEMO_TOKEN;

async function credentials(page: Page) {
  await page.getByRole("button", { name: "Credentials" }).click();
  await page.getByLabel("Human reviewer token").fill(reviewer!);
  await page.getByLabel("Local demo token").fill(demo!);
  await page.getByRole("button", { name: "Connect" }).click();
}

test("actual local demo, investigation, review, knowledge and chat", async ({page}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop" || !reviewer || !demo, "Run against the authorized isolated local demo stack");
  test.setTimeout(300_000);
  await page.goto("/");
  await expect(page.getByRole("heading", {name:"Overview",exact:true})).toBeVisible();
  await credentials(page);
  const previousIds = new Set((await (await page.request.get("/api/backend/incidents")).json()).map((item:{id:string})=>item.id));
  await page.getByRole("link",{name:"Local demo control"}).click();
  await expect(page.getByRole("heading",{name:"Local demo control"})).toBeVisible();
  await page.getByRole("button",{name:"Trigger scenario"}).click();
  await expect(page.getByText("Telemetry imported",{exact:true})).toBeVisible({timeout:90_000});
  let newId="";
  await expect.poll(async()=>{const rows=await (await page.request.get("/api/backend/incidents")).json();newId=rows.find((row:{id:string})=>!previousIds.has(row.id))?.id??"";return newId},{timeout:90_000}).not.toBe("");
  await page.getByRole("link",{name:"Overview",exact:true}).click();
  await expect(page.locator('a[href="/incidents?id='+newId+'"]')).toBeVisible({timeout:90_000});
  await page.screenshot({path:"test-results/desktop-overview.png",fullPage:true});
  await page.locator('a[href="/incidents?id='+newId+'"]').click();
  await expect(page.getByRole("heading",{name:"Incident investigation"})).toBeVisible();
  await page.getByRole("button",{name:"Start investigation"}).click();
  await expect(page.getByText("Review required",{exact:true}).first()).toBeVisible({timeout:120_000});
  await expect(page.getByText("Structured incident report persisted.",{exact:true})).toBeVisible({timeout:30_000});
  await expect(page.getByRole("heading",{name:"Evidence viewer"})).toBeVisible();
  await page.getByRole("button",{name:"Evidence 1",exact:true}).first().click();
  await expect(page.getByRole("heading",{name:"Ranked probable root causes"})).toBeVisible();
  await page.getByLabel("Review rationale").fill("Playwright isolated operator review");
  await page.getByRole("button",{name:"Approve recommendation"}).click();
  await expect(page.getByText("Approved",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Acknowledge",exact:true}).click();
  await page.getByRole("button",{name:"Mark resolved"}).click();
  await page.getByRole("button",{name:"Close incident"}).click();
  await expect(page.getByText("Closed",{exact:true}).first()).toBeVisible();
  for(const format of ["JSON","Markdown"]){
    const download=page.waitForEvent("download");
    await page.getByRole("button",{name:format,exact:true}).click();
    expect((await download).suggestedFilename()).toMatch(/incident-.*\.(json|md)$/);
  }
  await page.getByRole("button",{name:"Index reviewed history"}).click();
  await expect(page.getByText("Historical indexing").getByText("Ready",{exact:true})).toBeVisible({timeout:120_000});
  await page.evaluate(()=>window.scrollTo(0,0));
  await page.screenshot({path:"test-results/desktop-incident.png",fullPage:true});
  await page.getByRole("link",{name:"Open topology"}).click();
  await expect(page.locator(".react-flow__node")).toHaveCount(3,{timeout:20_000});
  await page.screenshot({path:"test-results/desktop-topology.png",fullPage:true});
  await page.getByRole("link",{name:"Live monitoring"}).click();
  await page.getByLabel("Severity",{exact:true}).selectOption("ERROR");
  await expect(page.getByRole("button",{name:/^[a-fA-F0-9]{10}…$/}).first()).toBeVisible();
  await page.getByRole("button",{name:/^[a-fA-F0-9]{10}…$/}).first().click();
  await expect(page.getByRole("heading",{name:"Distributed trace"})).toBeVisible();
  await expect(page.getByText(/Span [a-f0-9]{16}/).first()).toBeVisible();
  await page.getByRole("link",{name:"Knowledge base"}).click();
  const name="playwright-fixture-runbook.md";
  await page.getByLabel(/File \(PDF/).setInputFiles({name,mimeType:"text/markdown",buffer:Buffer.from("# Playwright test fixture\n\nPayment timeout investigation: inspect the downstream payment trace and latency before retrying. This is a test fixture runbook.")});
  await page.getByLabel("Source license").fill("LicenseRef-TestFixture");
  await page.getByRole("button",{name:"Upload and index"}).click();
  await expect(page.getByText("Document indexed successfully.")).toBeVisible({timeout:120_000});
  await page.getByLabel("Filter documents").fill(name);
  await page.getByRole("button",{name:"Preview",exact:true}).click();
  await expect(page.getByText(/Payment timeout investigation: inspect/).first()).toBeVisible();
  await page.getByRole("button",{name:"Update",exact:true}).click();
  await page.getByLabel(/File \(PDF/).setInputFiles({name,mimeType:"text/markdown",buffer:Buffer.from("# Updated Playwright fixture\n\nPayment timeout investigation: inspect the order client span and downstream payment server latency.")});
  await page.getByRole("button",{name:"Upload new version"}).click();
  await expect(page.getByText("Document indexed successfully.")).toBeVisible({timeout:120_000});
  await expect(page.getByText("v2",{exact:true})).toBeVisible({timeout:30_000});
  await page.getByRole("link",{name:"AI assistant"}).click();
  await page.getByLabel("Retrieval strategy").selectOption("v2");
  await page.getByLabel("Document type",{exact:true}).selectOption("runbook");
  await page.getByLabel("Your question").fill("How do I investigate payment timeout?");
  await page.getByRole("button",{name:"Ask",exact:true}).click();
  await expect(page.getByText("Deterministic offline test output")).toBeVisible({timeout:90_000});
  await page.getByRole("link",{name:"Knowledge base"}).click();
  await page.getByLabel("Filter documents").fill(name);
  page.once("dialog",dialog=>dialog.accept());
  await page.getByRole("button",{name:"Delete "+name}).click();
  await expect(page.getByText("Document deleted.")).toBeVisible();
  await page.getByRole("link",{name:"Model evaluation"}).click();
  await expect(page.getByRole("heading",{name:"Retrieval comparison"})).toBeVisible();
  await expect(page.getByRole("heading",{name:"Anomaly detection · held-out test"})).toBeVisible();
  await expect(page.getByRole("cell",{name:"Isolation forest",exact:true})).toBeVisible();
  await expect(page.getByRole("cell",{name:"V1",exact:true})).toBeVisible();
  await expect(page.getByRole("heading",{name:"Diagnosis accuracy and ablation"}).first()).toBeVisible();
  await page.screenshot({path:"test-results/desktop-evaluation.png",fullPage:true});
  await page.getByRole("link",{name:"Local demo control"}).click();
  await page.getByRole("button",{name:"Recover services"}).click();
  await expect(page.getByText("All testbed services recovered")).toBeVisible();
  await page.getByRole("button",{name:"Start healthy traffic"}).click();
  await expect(page.getByText("Telemetry imported",{exact:true})).toBeVisible({timeout:90_000});
});

test("desktop and mobile pages render without horizontal page overflow", async ({page},testInfo)=>{
  for(const [path,title] of pages){
    await page.goto(path);
    await expect(page.getByRole("heading",{name:title,exact:true}).first()).toBeVisible();
    await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+2)).toBe(true);
    if(path==="/"||path==="/topology"){
      // Wait for async content to settle before capturing the actual layout.
      await page.waitForTimeout(1000);
      await page.screenshot({path:"test-results/"+testInfo.project.name+(path==="/"?"-responsive-overview":"-responsive-topology")+".png",fullPage:true});
    }
  }
  if(testInfo.project.name==="mobile"){
    await page.getByRole("button",{name:"Open navigation"}).click();
    await expect(page.getByRole("link",{name:"Overview",exact:true})).toBeVisible();
    await page.getByRole("link",{name:"Overview",exact:true}).click();
    await expect(page.getByRole("heading",{name:"Overview",exact:true})).toBeVisible();
  }
  await page.getByRole("button",{name:"Switch to dark theme"}).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme","dark");
  await page.screenshot({path:"test-results/"+testInfo.project.name+"-dark.png",fullPage:true});
});

test("public read-only mode denies mutation and demo controls", async({page},testInfo)=>{
  test.skip(!process.env.PLAYWRIGHT_READ_ONLY || testInfo.project.name!=="desktop","Run with DASHBOARD_READ_ONLY=true");
  await page.goto("/demo");
  await expect(page.getByText("Local demo controls are disabled",{exact:true})).toBeVisible();
  expect((await page.request.post("/api/demo/run",{data:{scenario:"timeout",requests:8}})).status()).toBe(403);
  expect((await page.request.delete("/api/backend/documents/00000000-0000-0000-0000-000000000000")).status()).toBe(403);
});

test("production disables demo controls", async({page},testInfo)=>{
  test.skip(!process.env.PLAYWRIGHT_PRODUCTION_DEMO_GUARD || testInfo.project.name!=="desktop","Run with APP_ENV=production");
  await page.goto("/demo");
  await expect(page.getByText("Local demo controls are disabled",{exact:true})).toBeVisible();
  expect((await page.request.post("/api/demo/run",{data:{scenario:"timeout",requests:8}})).status()).toBe(403);
});

test("saved comprehensive benchmark renders only aggregate metrics", async({page})=>{
  test.skip(!process.env.PLAYWRIGHT_BENCHMARK,"Requires actual Module 11 benchmark output");
  const response=await page.request.get("/api/evaluation");
  expect(response.status()).toBe(200);
  const payload=await response.json();
  const run=payload.benchmarks.find((row:{suite:string;provider:string;mode:string})=>row.suite==="all"&&row.provider==="offline"&&row.mode==="full")
    ??payload.benchmarks.find((row:{suite:string;provider:string})=>row.suite==="all"&&row.provider==="offline");
  expect(run).toBeTruthy();
  expect(run.diagnosis.length).toBeGreaterThanOrEqual(6);
  expect(run.retrieval.rows.length).toBeGreaterThanOrEqual(4);
  expect(run.ml.length).toBe(3);
  expect(JSON.stringify(run)).not.toMatch(/"(?:fault_service|seeds|raw_predictions|audit_support|case_manifest)"/);
  await page.goto("/evaluation");
  await expect(page.getByRole("heading",{name:"Comprehensive AI benchmark"})).toBeVisible();
  await page.getByLabel("Benchmark run").selectOption(run.run_id);
  await expect(page.getByRole("cell",{name:"F · Verified topology agent",exact:true})).toBeVisible();
  await expect(page.getByRole("heading",{name:"Benchmark retrieval and ablations"})).toBeVisible();
  await expect(page.getByRole("heading",{name:"Benchmark anomaly detection"})).toBeVisible();
  await page.getByRole("button",{name:"Evidence and safety",exact:true}).click();
  await expect(page.getByRole("columnheader",{name:"Citation precision",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Performance",exact:true}).click();
  await expect(page.getByRole("columnheader",{name:"Input tokens",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Diagnosis accuracy",exact:true}).click();
  await page.getByText("Evaluation limitations",{exact:true}).click();
  await expect(page.getByText(/Citation precision and evidence coverage use deterministic/)).toBeVisible();
  await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+2)).toBe(true);
});
