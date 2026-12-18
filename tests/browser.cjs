/* Requires Playwright and a running Clipper instance; see tests/README.md. */
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({
    ...(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {}),
    args: ["--no-sandbox"]
  });
  try {
    const page = await browser.newPage({acceptDownloads:true});
    const errors=[];
    page.on("pageerror",e=>errors.push(e.message));
    await page.goto(process.env.CLIPPER_URL || "http://127.0.0.1:8765");
    await page.locator("#source").setInputFiles(process.env.TEST_VIDEO);
    await page.getByRole("button",{name:"Prepare video"}).click();
    await page.locator("#timeline").waitFor({state:"visible",timeout:90000});
    await page.locator("#suggestions button").first().click();
    await page.locator("#start").fill("1.25");
    await page.locator("#end").fill("4.50");
    await page.locator("#shape").selectOption("vertical");
    await page.getByRole("button",{name:"Render MP4"}).click();
    const downloadLink=page.getByRole("link",{name:"Download MP4"});
    await downloadLink.waitFor({timeout:90000});
    const [download] = await Promise.all([page.waitForEvent("download"),downloadLink.click()]);
    const result=await download.path();
    const probe=JSON.parse(execFileSync("ffprobe",["-v","error","-show_entries","stream=width,height,codec_type:format=duration","-of","json",result]));
    const picture=probe.streams.find(x=>x.codec_type==="video");
    assert.equal(picture.width,720);
    assert.equal(picture.height,1280);
    assert.ok(probe.streams.some(x=>x.codec_type==="audio"));
    assert.ok(Math.abs(Number(probe.format.duration)-3.25)<.10);
    await page.getByRole("button",{name:"Remove current video"}).click();
    await page.getByText("Video removed. Ready for another.").waitFor();
    assert.deepEqual(errors,[]);
    console.log("Browser upload, suggestions, trim, MP4 download and removal passed.",probe.format);
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
