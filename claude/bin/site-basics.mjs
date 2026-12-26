#!/usr/bin/env node
// site-basics: the small things every site ships with, checked on a live or preview link.
// The list and the reasons are in rules/site-basics.md. Read-only: it only fetches pages.
//
//   node ~/.claude/bin/site-basics.mjs <link-or-domain> [more links]
//        [--pages N]   on a big site, pages to sample: one or two of each kind (default 16).
//                      A site with up to 60 pages in its sitemap is checked whole.
//        [--all]       check every page in the sitemap (up to --max, default 300)
//        [--header "name: value"]   sent to the checked site only (a preview's bypass header)
//
// Exit code: 0 nothing missing, 1 something missing, 2 could not run.
import { createHash } from 'node:crypto';
import { realpathSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36';
// create-next-app's app/favicon.ico, the Vercel triangle (rules/design.md, 29 Nov 2026).
const TEMPLATE_ICO_MD5 = 'c30c7d42707a47a3f4591831641e50dc';
const STARTER_FILES = ['/vercel.svg', '/next.svg', '/file.svg', '/globe.svg', '/window.svg'];
const TEMPLATE_TITLE = /^(create next app|my app|next\.js|vite \+ react|react app|untitled)$/i;
// WhatsApp's own page (checked 26 Dec 2026): image under 600 KB, 300 px or wider, no wider than
// 4:1, and the head with the share tags inside the first 300 KB of the page.
const SHARE_FAIL_KB = 600, SHARE_TARGET_KB = 300, HEAD_LIMIT = 300_000;

export function imageInfo(b) {
  if (b.length > 24 && b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e) return { fmt: 'PNG', w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
  if (b.length > 4 && b[0] === 0xff && b[1] === 0xd8) {
    let i = 2;
    while (i + 9 < b.length) {
      if (b[i] !== 0xff) { i++; continue; }
      const m = b[i + 1];
      if (m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc) return { fmt: 'JPEG', h: b.readUInt16BE(i + 5), w: b.readUInt16BE(i + 7) };
      if (m === 0xd8 || (m >= 0xd0 && m <= 0xd7) || m === 0x01 || m === 0xff) { i += m === 0xff ? 1 : 2; continue; }
      i += 2 + b.readUInt16BE(i + 2);
    }
    return { fmt: 'JPEG', w: 0, h: 0 };
  }
  if (b.length > 10 && b.subarray(0, 3).toString('latin1') === 'GIF') return { fmt: 'GIF', w: b.readUInt16LE(6), h: b.readUInt16LE(8) };
  if (b.length > 6 && b[0] === 0 && b[1] === 0 && b[2] === 1 && b[3] === 0) {
    const n = b.readUInt16LE(4), sizes = [];
    for (let k = 0; k < n && 6 + k * 16 + 1 < b.length; k++) sizes.push(b[6 + k * 16] || 256);
    return { fmt: 'ICO', sizes, w: Math.max(0, ...sizes), h: Math.max(0, ...sizes) };
  }
  if (b.length > 12 && b.subarray(8, 12).toString('latin1') === 'WEBP') return { fmt: 'WEBP', w: 0, h: 0 };
  if (b.subarray(0, 400).toString('utf8').includes('<svg')) return { fmt: 'SVG', w: 0, h: 0 };
  return { fmt: 'unknown', w: 0, h: 0 };
}

const attr = (tag, name) => { const m = tag.match(new RegExp('\\s' + name + '\\s*=\\s*(?:"([^"]*)"|\'([^\']*)\')', 'i')); return m ? (m[1] ?? m[2] ?? '') : ''; };
const decode = s => s.replace(/&amp;/g, '&').replace(/&#x27;|&#39;/g, "'").replace(/&quot;/g, '"').trim();

export function readHead(html) {
  const metas = [...html.matchAll(/<meta\b[^>]*>/gi)].map(m => m[0]);
  const links = [...html.matchAll(/<link\b[^>]*>/gi)].map(m => m[0]);
  const meta = k => { const t = metas.find(t => attr(t, 'property').toLowerCase() === k || attr(t, 'name').toLowerCase() === k); return t ? decode(attr(t, 'content')) : ''; };
  const rel = re => links.filter(t => re.test(attr(t, 'rel')));
  const headEnd = html.search(/<\/head>/i);
  return {
    title: decode((html.match(/<title[^>]*>([^<]*)<\/title>/i) || [, ''])[1]), desc: meta('description'),
    ogTitle: meta('og:title'), ogDesc: meta('og:description'), ogImage: meta('og:image'), ogUrl: meta('og:url'),
    twCard: meta('twitter:card'), theme: meta('theme-color'),
    canonical: decode(attr(rel(/^canonical$/i)[0] || '', 'href')),
    icons: rel(/^(shortcut )?icon$/i).map(t => ({ href: decode(attr(t, 'href')), sizes: attr(t, 'sizes'), type: attr(t, 'type').toLowerCase() })),
    apple: decode(attr(rel(/^apple-touch-icon/i)[0] || '', 'href')),
    manifest: decode(attr(rel(/^manifest$/i)[0] || '', 'href')),
    langs: rel(/^alternate$/i).filter(t => attr(t, 'hreflang')).map(t => ({ lang: attr(t, 'hreflang').toLowerCase(), href: decode(attr(t, 'href')) })),
    orgLogo: /"@type"\s*:\s*"Organization"[\s\S]{0,800}?"logo"/i.test(html) || /"logo"[\s\S]{0,800}?"@type"\s*:\s*"Organization"/i.test(html),
    headBytes: headEnd < 0 ? 0 : Buffer.byteLength(html.slice(0, headEnd)),
  };
}

// Is `otherHost` another address of the site being checked? The real domain named in a
// preview's canonical link or sitemap is. So is a second vercel.app address: a preview page
// names its images on the branch alias, which is the same build under another name (and sits
// behind the same login, so fetching it there returns a login page, not the image).
export function isSameSite(pageHost, otherHost, siteHosts) {
  if (pageHost === otherHost) return false;
  if (siteHosts && siteHosts.has(otherHost)) return true;
  return pageHost.endsWith('.vercel.app') && otherHost.endsWith('.vercel.app');
}

async function pool(items, n, fn) {
  const out = new Array(items.length); let next = 0;
  await Promise.all(Array.from({ length: Math.min(n, items.length) }, async () => { while (next < items.length) { const i = next++; out[i] = await fn(items[i], i); } }));
  return out;
}

export async function checkSite(target, opts = {}) {
  const res = { target, missing: [], look: [], pages: 0, notes: [] };
  const miss = m => { if (!res.missing.includes(m)) res.missing.push(m); };
  const look = m => { if (!res.look.includes(m)) res.look.push(m); };
  const start = new URL(/^https?:\/\//i.test(target) ? target : 'https://' + target);
  const own = new Set([start.host]);
  const get = async (url, bin = false) => {
    const u = new URL(url);
    const headers = { 'user-agent': UA, accept: '*/*', connection: 'close', ...(own.has(u.host) ? opts.headers || {} : {}) };
    try {
      const r = await fetch(u, { headers, redirect: 'follow', signal: AbortSignal.timeout(opts.timeoutMs || 20000) });
      const buf = Buffer.from(await r.arrayBuffer());
      return { ok: r.ok, status: r.status, url: r.url, type: (r.headers.get('content-type') || '').toLowerCase(), buf, text: bin ? '' : buf.toString('utf8') };
    } catch (e) { return { ok: false, status: 0, url: String(url), type: '', buf: Buffer.alloc(0), text: '', err: String(e.message || e).slice(0, 60) }; }
  };

  const home = await get(start.href);
  if (!home.ok) { res.error = `the page did not load (${home.status || home.err})`; return res; }
  const base = new URL(home.url); own.add(base.host);
  // Addresses in the page may name the real domain while a preview is being checked. Read them
  // from the build that was asked for.
  const here = u => { const x = new URL(String(u).replace(/&amp;/g, '&'), base); if (!own.has(x.host) && isSameSite(base.host, x.host, opts.siteHosts)) { x.protocol = base.protocol; x.host = base.host; } return x.href; };
  const h = readHead(home.text);
  opts.siteHosts = new Set([...(opts.siteHosts || [])]);
  for (const c of [h.canonical, h.ogUrl]) { try { if (c) opts.siteHosts.add(new URL(c, base).host); } catch { /* not an address */ } }

  // ---- once per site ----
  if (h.headBytes > HEAD_LIMIT) miss(`the page head ends ${Math.round(h.headBytes / 1024)} KB in; WhatsApp reads share tags from the first 300 KB only`);
  const ico = await get(new URL('/favicon.ico', base).href, true); const icoInfo = imageInfo(ico.buf);
  let showable = false, big = false;
  if (ico.ok) {
    if (createHash('md5').update(ico.buf).digest('hex') === TEMPLATE_ICO_MD5) miss('favicon.ico is still the starter template (the Vercel triangle)');
    else if (icoInfo.fmt !== 'ICO') miss(`favicon.ico is really a ${icoInfo.fmt} file`);
    else showable = true;
  }
  const declared = h.icons.filter(i => i.href && !/^data:/.test(i.href)).slice(0, 8);
  const got = await pool(declared, 4, async ic => ({ ic, r: await get(here(ic.href), true) }));
  let svgOnly = declared.length > 0;
  for (const { ic, r } of got) {
    if (!r.ok) { miss(`an icon link is broken: ${new URL(ic.href, base).pathname} (${r.status})`); svgOnly = false; continue; }
    const d = imageInfo(r.buf);
    if (d.fmt !== 'SVG') svgOnly = false;
    const says = ic.type.includes('png') || /\.png(\?|$)/i.test(ic.href) ? 'PNG' : ic.type.includes('jpeg') || /\.jpe?g(\?|$)/i.test(ic.href) ? 'JPEG' : /\.ico(\?|$)/i.test(ic.href) || ic.type.includes('icon') ? 'ICO' : '';
    if (says && d.fmt !== says && d.fmt !== 'unknown') miss(`an icon named ${says} is really a ${d.fmt}: ${new URL(ic.href, base).pathname}`);
    if (['PNG', 'JPEG', 'GIF'].includes(d.fmt) && d.w >= 48 && d.w === d.h) showable = true;
    if (d.fmt === 'ICO' && createHash('md5').update(r.buf).digest('hex') !== TEMPLATE_ICO_MD5) showable = true;
    if (d.fmt === 'PNG' && d.w >= 192 && d.w === d.h) big = true;
    const want = (ic.sizes.match(/^(\d+)x\d+$/i) || [])[1];
    if (want && d.w && d.fmt !== 'ICO' && String(d.w) !== want) look(`an icon says ${ic.sizes} but is ${d.w}x${d.h}: ${new URL(ic.href, base).pathname}`);
  }
  if (!showable) miss(svgOnly && !ico.ok ? 'the only tab icon is an SVG; Google Search shows a grey globe without an ICO or PNG' : 'no tab icon Google can show (a real favicon.ico, or a square PNG of 48 px or more)');
  else {
    if (!big) look('no square PNG icon of 192 px or more (the size phones and Google ask for)');
    if (!ico.ok) look('no /favicon.ico file (icons are declared another way, which is fine for browsers and Google)');
  }
  if (!h.apple) miss('no iPhone home-screen icon (apple-touch-icon)');
  else { const r = await get(here(h.apple), true), d = imageInfo(r.buf); if (!r.ok) miss('the iPhone home-screen icon link is broken'); else if (d.w && d.w < 180) look(`the iPhone home-screen icon is only ${d.w} px (180 is the size iPhones use)`); }

  const nf = await get(new URL('/zz-no-such-page-' + Date.now().toString(36), base).href);
  if (nf.status !== 404) miss(`a made-up address answers ${nf.status || 'nothing'}, not 404`);
  const rb = await get(new URL('/robots.txt', base).href);
  if (!rb.ok) miss('robots.txt is missing');
  else if (/^\s*user-agent:\s*\*\s*[\r\n]+(?:\s*#.*[\r\n]+)*\s*disallow:\s*\/\s*$/im.test(rb.text)) miss('robots.txt tells every crawler to stay out of the whole site');
  const starters = await pool(STARTER_FILES, 5, async f => ((await get(new URL(f, base).href, true)).status === 200 ? f : null));
  if (starters.some(Boolean)) look('starter-template files are still public: ' + starters.filter(Boolean).join(', '));
  if (!h.canonical) look('no canonical link on the home page');
  if (!h.manifest) look('no web manifest (the name and icon used when the site is saved to a phone)');
  if (!h.theme) look('no theme colour for the phone browser bar');
  if (!h.orgLogo) look('no organisation logo in the structured data on the home page');

  // ---- which pages ----
  let locs = [];
  const sm = await get(new URL('/sitemap.xml', base).href);
  const readLocs = t => [...t.matchAll(/<loc>\s*(?:<!\[CDATA\[)?\s*([^<\]\s]+)/gi)].map(m => m[1].replace(/&amp;/g, '&'));
  if (!sm.ok) miss(`sitemap.xml is missing (${sm.status || sm.err})`);
  else {
    locs = readLocs(sm.text);
    if (/<sitemapindex/i.test(sm.text)) {
      for (const l of locs) { try { opts.siteHosts.add(new URL(l).host); } catch { /* skip */ } }
      const kids = await pool(locs.slice(0, 5), 5, async l => readLocs((await get(here(l))).text));
      locs = kids.flat();
    }
    for (const l of locs.slice(0, 50)) { try { opts.siteHosts.add(new URL(l).host); } catch { /* skip */ } }
    if (!locs.length) miss('sitemap.xml lists no pages');
  }
  const paths = [...new Set(locs.map(l => { try { const u = new URL(l); return u.pathname + u.search; } catch { return ''; } }).filter(p => p && p !== '/'))];
  // A small site is checked whole. A big one is sampled by kind of page: one or two from each
  // section, with the language prefix folded away so /es/worlds/x and /worlds/x count as one kind.
  let chosen;
  if (opts.all || (opts.pages == null && paths.length <= 60)) chosen = paths.slice(0, opts.max || 300);
  else {
    const bySection = new Map();
    for (const p of paths) {
      const seg = p.split('?')[0].split('/').filter(Boolean);
      const lang = /^[a-z]{2}(-[a-z0-9]{2,4})?$/i.test(seg[0] || '');
      const s = lang ? (seg[1] ? seg[1] + (seg.length > 2 ? '/*' : '') : '(home in another language)') : seg[0] + (seg.length > 1 ? '/*' : '');
      if (!bySection.has(s)) bySection.set(s, []);
      bySection.get(s).push(p);
    }
    const first = [...bySection.values()].map(v => v[0]), second = [...bySection.values()].filter(v => v.length > 1).map(v => v[v.length - 1]);
    chosen = [...first, ...second].slice(0, opts.pages ?? 16);
  }
  res.notes.push(`${paths.length + 1} pages in the sitemap`);

  // ---- language links (hreflang) must point both ways ----
  // Google ignores a language link that the other page does not return. Found by hand on
  // 26 Dec 2026: every translated home page of one product named the English one, and the
  // English one named none of them. For each checked page that lists other languages, the
  // default version and one other are opened and must list this page back.
  const heads = new Map([['/', Promise.resolve(h)]]);
  const pathOf = u => { try { const x = new URL(here(u)); return x.host === base.host ? (x.pathname.replace(/\/+$/, '') || '/') + x.search : ''; } catch { return ''; } };
  const headOf = p => { if (!heads.has(p)) heads.set(p, get(new URL(p, base).href).then(r => (r.ok ? readHead(r.text) : null))); return heads.get(p); };
  const oneWay = [];
  const checkLanguageLinks = async (path, hh) => {
    if (!hh.langs.length) return;
    const self = pathOf(new URL(path, base).href);
    const others = hh.langs.map(l => ({ lang: l.lang, path: pathOf(l.href) })).filter(l => l.path);
    if (!others.length) return;   // every version lives on another domain: not checked here
    if (!others.some(l => l.path === self)) look(`the language links on ${path} do not include the page itself`);
    if (!hh.langs.some(l => l.lang === 'x-default')) look(`no default language link (x-default) on ${path}`);
    const def = others.find(l => l.lang === 'x-default' && l.path !== self);
    const other = others.find(l => l.lang !== 'x-default' && l.path !== self && (!def || l.path !== def.path));
    for (const t of [def, other]) {
      if (!t) continue;
      const th = await headOf(t.path);
      if (!th) continue;   // a page that does not load is reported where it is checked
      if (!th.langs.some(l => pathOf(l.href) === self)) oneWay.push(`${path} names ${t.path} as its ${t.lang === 'x-default' ? 'default' : t.lang} version, but ${t.path} does not link back`);
    }
  };

  // ---- every chosen page ----
  const images = new Map();
  const shareImage = src => { const u = here(src); if (!images.has(u)) images.set(u, get(u, true).then(r => ({ status: r.status, type: r.type.split(';')[0], kb: Math.round(r.buf.length / 1024), ...imageInfo(r.buf) }))); return images.get(u); };
  const checkPage = async (path, head, loaded) => {
    const r = loaded || await get(new URL(path, base).href);
    if (!r.ok) { miss(`a page in the sitemap does not load: ${path} (${r.status || r.err})`); return; }
    res.pages++;
    const hh = head || readHead(r.text);
    if (!hh.title || TEMPLATE_TITLE.test(hh.title)) miss(`the page title is ${hh.title ? `still the template ("${hh.title}")` : 'missing'} on ${path}`);
    if (!hh.desc) miss(`no page description on ${path}`);
    if (!hh.ogTitle || !hh.ogDesc) miss(`the share title or share text is missing on ${path}`);
    if (!hh.ogUrl) look(`no share address tag (og:url) on ${path}; WhatsApp asks for one`);
    if (hh.twCard !== 'summary_large_image') look(`no large-card tag for X on ${path}`);
    if (path !== '/' && hh.title && hh.title === h.title) look(`${path} has the same title as the home page`);
    await checkLanguageLinks(path, hh);
    if (!hh.ogImage) { miss(`no share image on ${path}`); return; }
    const s = await shareImage(hh.ogImage);
    if (s.status !== 200) { miss(`the share image on ${path} does not load (${s.status || 'no answer'})`); return; }
    // A 200 that is a web page (a login wall, an error page) is not an image, whatever its size.
    if (s.fmt === 'unknown' || /^text\//.test(s.type)) { miss(`the share image address on ${path} does not return a picture (it returns ${s.type || 'something that is not an image'})`); return; }
    if (s.kb > SHARE_FAIL_KB) miss(`the share image on ${path} is ${s.kb} KB; WhatsApp drops it above ${SHARE_FAIL_KB} KB`);
    else if (s.kb > SHARE_TARGET_KB) look(`the share image on ${path} is ${s.kb} KB; the target is under ${SHARE_TARGET_KB} KB`);
    if (s.fmt === 'SVG') miss(`the share image on ${path} is not a picture apps can show (${s.fmt})`);
    if (s.w && s.w < 300) miss(`the share image on ${path} is only ${s.w} px wide; WhatsApp needs 300 or more`);
    if (s.w && s.h && s.w / s.h > 4) miss(`the share image on ${path} is wider than 4:1 (${s.w}x${s.h}); WhatsApp will not show it`);
    else if (s.w && s.h && (s.w < 1200 || Math.abs(s.w / s.h - 1200 / 630) > 0.07)) look(`the share image on ${path} is ${s.w}x${s.h}; the wide card everywhere is 1200x630`);
    if (!/^https?:\/\//i.test(hh.ogImage)) miss(`the share image address on ${path} is not a full address (it needs https:// and the domain)`);
  };
  await checkPage('/', h, home);
  await pool(chosen, 6, p => checkPage(p));
  const pairs = [...new Set(oneWay)].sort();
  for (const p of pairs.slice(0, 5)) miss(`${p}; Google ignores language links that are not returned`);
  if (pairs.length > 5) miss(`${pairs.length - 5} more language links are not returned`);
  return res;
}

export function printResult(r, log = console.log) {
  if (r.error) { log(`\n== ${r.target}\n   COULD NOT CHECK  ${r.error}`); return; }
  log(`\n== ${r.target}  (${r.pages} pages checked, ${r.notes.join(', ')})`);
  for (const m of r.missing) log('   MISSING  ' + m);
  for (const m of r.look) log('   look     ' + m);
  if (!r.missing.length && !r.look.length) log('   all there');
}

async function main() {
  const args = process.argv.slice(2), targets = [], opts = { headers: {} };
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a === '--all') opts.all = true;
    else if (a === '--pages') opts.pages = Number(args[++i]);
    else if (a === '--max') opts.max = Number(args[++i]);
    else if (a === '--header') { const v = args[++i] || '', k = v.indexOf(':'); if (k > 0) opts.headers[v.slice(0, k).trim()] = v.slice(k + 1).trim(); }
    else if (a.startsWith('--')) { console.error('unknown option ' + a); process.exit(2); }
    else targets.push(a);
  }
  if (!targets.length) { console.error('usage: site-basics.mjs <link-or-domain>... [--pages N] [--all] [--header "name: value"]'); process.exit(2); }
  let missing = 0, lookAt = 0, failed = 0;
  for (const t of targets) {
    const r = await checkSite(t, { ...opts, siteHosts: new Set() });
    printResult(r); missing += r.missing.length; lookAt += r.look.length; if (r.error) failed++;
  }
  console.log(`\nRESULT: ${missing} missing, ${lookAt} to look at, across ${targets.length} site${targets.length > 1 ? 's' : ''}${failed ? `, ${failed} could not be checked` : ''}`);
  // Not process.exit(): on Windows it can crash Node while fetch still holds open connections.
  process.exitCode = failed ? 2 : missing ? 1 : 0;
}

const runAsScript = (() => { try { return realpathSync(process.argv[1]).toLowerCase() === realpathSync(fileURLToPath(import.meta.url)).toLowerCase(); } catch { return false; } })();
if (runAsScript) main();
