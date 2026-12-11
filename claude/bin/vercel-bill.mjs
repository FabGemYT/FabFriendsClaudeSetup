#!/usr/bin/env node
// Vercel bill per project per day, read-only (rules/vercel-cost.md, from a live mobile app's Dec 2026
// bill: $0.70 a day became $60 a day and went unnoticed for three weeks).
//
//   node --env-file=~/.claude/.env.local ~/.claude/bin/vercel-bill.mjs [project] [--days=30] [--team=<id>]
//
// No project: one line per project with its total and its last day. With a project: one line
// per day with the three services that cost most. A day costing over 3x the median of the 14
// days before it (and over $2) is flagged. Rows come from GET /v1/billing/charges (one row per
// service, region and day; summed here). The dollars are for trends: the API applies the plan's
// included allowances relative to the window asked for, so invoice totals come from the
// project's Usage tab (measured 7 Dec 2026: the same 19 days read $729 to $797).
const args = process.argv.slice(2);
const opt = (k, d) => args.find((a) => a.startsWith(`--${k}=`))?.split("=")[1] ?? d;
const project = args.find((a) => !a.startsWith("--"));
const days = Number(opt("days", 30));
const team = opt("team", process.env.VERCEL_TEAM_ID || "team_pIjRns3KqJ9A04mN7X2OpxkL");
if (!process.env.VERCEL_TOKEN) {
  console.error("VERCEL_TOKEN missing: run with --env-file=~/.claude/.env.local");
  process.exit(1);
}

// The API returns whole Pacific days (08:00 to 08:00 UTC in winter), labelled by their date,
// whatever start time it is given, and only days that ended before `to` (measured 11 Dec
// 2026), so the newest day shown is the last one that has finished.
const today = new Date(new Date().toISOString().slice(0, 10) + "T00:00:00Z");
const to = new Date(today.getTime() + 86400000);
const from = new Date(today.getTime() - (days + 14) * 86400000);
const url = `https://api.vercel.com/v1/billing/charges?teamId=${team}&from=${from.toISOString()}&to=${to.toISOString()}`;
const res = await fetch(url, { headers: { Authorization: `Bearer ${process.env.VERCEL_TOKEN}` } });
if (!res.ok) {
  console.error(`billing API ${res.status}: ${(await res.text()).slice(0, 200)}`);
  process.exit(1);
}
const rows = (await res.text()).split("\n").filter(Boolean).map((l) => JSON.parse(l));

// cost[project][day][service] = dollars
const cost = {};
for (const r of rows) {
  const p = r.Tags?.ProjectName || "(team)";
  const d = String(r.ChargePeriodStart).slice(0, 10);
  const s = r.ServiceName || "?";
  ((cost[p] ??= {})[d] ??= {})[s] = (cost[p][d][s] || 0) + (Number(r.BilledCost) || 0);
}
const total = (o) => Object.values(o).reduce((a, b) => a + b, 0);
const median = (xs) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.floor(s.length / 2)] : 0; };
const shown = (p) => Object.keys(cost[p]).sort().slice(-days);
const flag = (p, d) => {
  const all = Object.keys(cost[p]).sort();
  const i = all.indexOf(d);
  const before = all.slice(Math.max(0, i - 14), i).map((x) => total(cost[p][x]));
  const today = total(cost[p][d]);
  return before.length >= 3 && today > 2 && today > 3 * median(before);
};
const $ = (n) => `$${n.toFixed(2)}`;

if (!project) {
  console.log(`Vercel bill, last ${days} days (team ${team})\n`);
  const list = Object.keys(cost).map((p) => {
    const ds = shown(p);
    const sum = ds.reduce((a, d) => a + total(cost[p][d]), 0);
    const last = ds[ds.length - 1];
    const flagged = ds.filter((d) => flag(p, d));
    return { p, sum, last, lastCost: last ? total(cost[p][last]) : 0, flagged };
  }).sort((a, b) => b.sum - a.sum);
  for (const x of list) {
    console.log(`${$(x.sum).padStart(10)}  ${x.p.padEnd(28)} last day ${x.last ?? "-"} ${$(x.lastCost).padStart(8)}${x.flagged.length ? `  ⚠ ${x.flagged.length} spike day(s), first ${x.flagged[0]}` : ""}`);
  }
  console.log(`\nOne project, day by day: add its name.`);
} else {
  if (!cost[project]) {
    console.error(`no charges for "${project}". Projects with charges: ${Object.keys(cost).join(", ")}`);
    process.exit(1);
  }
  console.log(`${project}, last ${days} days\n`);
  let sum = 0;
  for (const d of shown(project)) {
    const day = cost[project][d];
    const t = total(day);
    sum += t;
    const top = Object.entries(day).sort((a, b) => b[1] - a[1]).slice(0, 3).filter(([, v]) => v >= 0.01).map(([k, v]) => `${k} ${$(v)}`).join(", ");
    console.log(`${d}  ${$(t).padStart(8)}${flag(project, d) ? "  ⚠" : "   "}  ${top}`);
  }
  console.log(`\ntotal ${$(sum)}. ⚠ = over 3x the median of the 14 days before. Who is calling: dashboard > Firewall > Traffic (rules/vercel-cost.md).`);
  console.log("Dollars show trends; the invoice's totals are on the project's Usage tab.");
}
