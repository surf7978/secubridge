import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const repositoryRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const projectRoot = path.join(repositoryRoot, "frontend", "vercel-project");
const outputRoot = path.join(repositoryRoot, "tmp", "vercel-preview-deployment");
const dashboardPath = path.join(repositoryRoot, "frontend", "ui", "dashboard", "index.html");
const clientPath = path.join(repositoryRoot, "frontend", "ui", "workflow", "workflow-client.mjs");
const authPath = path.join(repositoryRoot, "frontend", "ui", "auth");
const activityAssets = ["member-activity.mjs", "password-dashboard.css"];
const activityOutput = path.join(outputRoot, "member-activity-assets");
const dashboard = await readFile(dashboardPath, "utf8");
const oldAsset = "/demo/assets/account.js?v=2";
const newAsset = "/demo/assets/password-account.mjs?v=4";

if (!dashboard.includes(oldAsset)) {
  throw new Error("The dashboard account asset reference changed; review the preview build before deploying.");
}

await rm(outputRoot, { recursive: true, force: true });
await mkdir(path.join(outputRoot, "api"), { recursive: true });
await mkdir(path.join(outputRoot, "demo", "assets"), { recursive: true });
await writeFile(path.join(outputRoot, "vercel.json"), await readFile(path.join(projectRoot, "vercel.json")));
await writeFile(path.join(outputRoot, "api", "proxy.js"), await readFile(path.join(projectRoot, "api", "proxy.js")));
await mkdir(activityOutput, { recursive: true });
for (const asset of activityAssets) {
  await writeFile(path.join(activityOutput, asset), await readFile(path.join(authPath, asset)));
}
const accountDashboard = dashboard.replaceAll(oldAsset, newAsset)
  .replace(/\/demo\/assets\/(member-activity\.mjs|password-dashboard\.css)(?:\?v=\d+)?/g, "/member-activity-assets/$1")
  .replace("Demo workspace", "보안 조치 작업 공간")
  .replace('<a id="account-profile-link"', '<a id="account-admin-link" href="/admin" hidden>관리자 권한 관리</a><a id="account-profile-link"')
  .replace('href="/account">내 계정</a>', 'href="/account">프로필</a>')
  .replace('<head>', '<head><link rel="icon" type="image/png" href="/password-assets/secubridge-favicon.png?v=3">');
await writeFile(path.join(outputRoot, "demo.html"), accountDashboard);
await writeFile(path.join(outputRoot, "demo", "assets", "workflow-client.mjs"), await readFile(clientPath));

const files = [
  "vercel.json",
  "api/proxy.js",
  "demo.html",
  "demo/assets/workflow-client.mjs",
  ...activityAssets.map(asset => `member-activity-assets/${asset}`),
];
console.log(JSON.stringify({ outputRoot, files }));
