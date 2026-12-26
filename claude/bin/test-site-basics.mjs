#!/usr/bin/env node
// Tests for bin/site-basics.mjs. A local server plays one small site per case, and each case
// breaks one thing and expects the checker to name it. No network beyond 127.0.0.1.
//   node ~/.claude/bin/test-site-basics.mjs
import http from 'node:http';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { checkSite, isSameSite } from './site-basics.mjs';

const pad = (head, bytes) => Buffer.concat([head, Buffer.alloc(Math.max(0, bytes - head.length))]);
const png = (w, h, bytes = 2000) => { const b = Buffer.alloc(33); Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]).copy(b); b.writeUInt32BE(13, 8); b.write('IHDR', 12, 'latin1'); b.writeUInt32BE(w, 16); b.writeUInt32BE(h, 20); return pad(b, bytes); };
const jpeg = (w, h, bytes = 2000) => { const b = Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x04, 0x00, 0x00, 0xff, 0xc0, 0x00, 0x11, 0x08, 0, 0, 0, 0, 0x03]); b.writeUInt16BE(h, 13); b.writeUInt16BE(w, 15); return pad(b, bytes); };
const ico = sizes => { const b = Buffer.alloc(6 + sizes.length * 16); b.writeUInt16LE(1, 2); b.writeUInt16LE(sizes.length, 4); sizes.forEach((s, i) => { b[6 + i * 16] = s; b[7 + i * 16] = s; }); return b; };
const svg = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"></svg>');

function goodSite(origin) {
  const page = (title, o = {}) => `<!doctype html><html><head><title>${title}</title>
<meta name="description" content="${o.desc ?? 'What this page is about.'}">
${o.noOgTitle ? '' : `<meta property="og:title" content="${title}">`}
<meta property="og:description" content="Share text.">
<meta property="og:url" content="${o.site ?? origin}${o.path ?? '/'}">
${o.noImage ? '' : `<meta property="og:image" content="${o.image ?? origin + '/og.png'}">`}
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#000000">
<link rel="canonical" href="${o.site ?? origin}${o.path ?? '/'}">
<link rel="icon" href="/favicon.ico">
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png">
<link rel="apple-touch-icon" href="/apple.png">
<link rel="manifest" href="/manifest.webmanifest">
<script type="application/ld+json">{"@type":"Organization","name":"X","logo":"${origin}/icon-192.png"}</script>
${o.extraHead ?? ''}</head><body><h1>${title}</h1></body></html>`;
  return {
    page,
    routes: {
      '/': () => page('Home page of the shop'),
      '/pricing': () => page('Pricing', { path: '/pricing' }),
      '/blog/a': () => page('A blog post', { path: '/blog/a' }),
      '/favicon.ico': () => ico([16, 32, 48]),
      '/icon-192.png': () => png(192, 192),
      '/apple.png': () => png(180, 180),
      '/og.png': () => png(1200, 630, 80 * 1024),
      '/manifest.webmanifest': () => '{"name":"X"}',
      '/robots.txt': () => 'User-agent: *\nAllow: /\nDisallow: /api\n',
      '/sitemap.xml': () => `<urlset><url><loc>${origin}/</loc></url><url><loc>${origin}/pricing</loc></url><url><loc>${origin}/blog/a</loc></url></urlset>`,
    },
  };
}

let site, requireHeader = null;
const server = http.createServer((req, res) => {
  const path = new URL(req.url, 'http://x').pathname;
  if (requireHeader && req.headers[requireHeader] !== '1') { res.writeHead(401); return res.end('no'); }
  const r = site.routes[path];
  if (!r) { res.writeHead(site.soft404 ? 200 : 404, { 'content-type': 'text/html' }); return res.end('<html><head><title>Not found</title></head></html>'); }
  const body = r();
  if (body === 500) { res.writeHead(500); return res.end('boom'); }
  res.writeHead(200, { 'content-type': Buffer.isBuffer(body) ? 'application/octet-stream' : path.endsWith('.xml') ? 'application/xml' : path.endsWith('.txt') ? 'text/plain' : 'text/html' });
  res.end(body);
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const origin = `http://127.0.0.1:${server.address().port}`;

// The good site in three languages. Every page lists every version and a default, unless
// `lists` gives a page its own list ({} for none). `host` is where the links point: the
// real domain, when the site being checked is a preview of it.
const multilingual = (s, o = {}) => {
  const host = o.host ?? origin, all = { en: '/', fr: '/fr', de: '/de' };
  const links = list => Object.entries(list).map(([l, p]) => `<link rel="alternate" hrefLang="${l}" href="${/^https?:/.test(p) ? p : host + p}">`).join('\n');
  const full = { ...all, 'x-default': '/' };
  const titles = { '/': 'Home page of the shop', '/fr': 'Accueil de la boutique', '/de': 'Startseite des Shops' };
  for (const p of Object.values(all)) s.routes[p] = () => s.page(titles[p], { path: p, site: o.host, extraHead: links(o.lists?.[p] ?? full) });
  s.routes['/sitemap.xml'] = () => `<urlset>${[...Object.values(all), '/pricing', '/blog/a'].map(p => `<url><loc>${host}${p}</loc></url>`).join('')}</urlset>`;
};

// name, how to break the good site, where the message must appear, the words it must contain
const cases = [
  ['a complete site passes clean', s => {}, 'clean', ''],
  ['a site in three languages whose pages point at each other passes clean', s => multilingual(s), 'clean', ''],
  ['the home page lists no languages while the translated ones name it (found 26 Dec 2026)', s => multilingual(s, { lists: { '/': {} } }), 'missing', '/fr names / as its default version, but / does not link back'],
  ['the same gap is reported from every translated page that was checked', s => multilingual(s, { lists: { '/': {} } }), 'missing', '/de names / as its default version, but / does not link back'],
  ['one translated page does not link back', s => multilingual(s, { lists: { '/de': {} } }), 'missing', '/fr names /de as its de version, but /de does not link back'],
  ['language links that leave out the page itself', s => multilingual(s, { lists: { '/fr': { en: '/', de: '/de', 'x-default': '/' } } }), 'look-only', 'the language links on /fr do not include the page itself'],
  ['language links with no default version', s => multilingual(s, { lists: { '/': { en: '/', fr: '/fr', de: '/de' }, '/fr': { en: '/', fr: '/fr', de: '/de' }, '/de': { en: '/', fr: '/fr', de: '/de' } } }), 'look-only', 'no default language link (x-default) on /'],
  ['a language version on another domain is left alone', s => multilingual(s, { lists: { '/': { en: '/', fr: '/fr', de: '/de', nl: 'https://shop.example.nl/', 'x-default': '/' } } }), 'clean', ''],
  ['a preview whose language links name the real domain is checked on its own pages', s => multilingual(s, { host: 'https://shop.example' }), 'clean', ''],
  ['a preview whose home page lists no languages is still caught', s => multilingual(s, { host: 'https://shop.example', lists: { '/': {} } }), 'missing', '/fr names / as its default version, but / does not link back'],
  ['a page deep in the site has no share image', s => { s.routes['/pricing'] = () => s.page('Pricing', { path: '/pricing', noImage: true }); }, 'missing', 'no share image on /pricing'],
  ['share image over 600 KB', s => { s.routes['/og.png'] = () => png(1200, 630, 700 * 1024); }, 'missing', 'is 700 KB; WhatsApp drops it'],
  ['share image between 300 and 600 KB is only a note', s => { s.routes['/og.png'] = () => jpeg(1200, 630, 350 * 1024); }, 'look-only', 'is 350 KB; the target'],
  ['share image too narrow', s => { s.routes['/og.png'] = () => png(200, 105); }, 'missing', 'only 200 px wide'],
  ['share image wider than 4:1', s => { s.routes['/og.png'] = () => png(2000, 400); }, 'missing', 'wider than 4:1'],
  ['share image link is dead', s => { delete s.routes['/og.png']; }, 'missing', 'does not load'],
  ['share image address is not a full address', s => { s.routes['/'] = () => s.page('Home page of the shop', { image: '/og.png' }); }, 'missing', 'not a full address'],
  ['share image is an SVG', s => { s.routes['/og.png'] = () => svg; }, 'missing', 'not a picture apps can show'],
  ['share image address returns a web page (a login wall)', s => { s.routes['/og.png'] = () => '<html><body>' + 'Log in to continue. '.repeat(40000) + '</body></html>'; }, 'missing', 'does not return a picture (it returns text/html)'],
  ['share title missing', s => { s.routes['/'] = () => s.page('Home page of the shop', { noOgTitle: true }); }, 'missing', 'share title or share text is missing on /'],
  ['the starter title was never changed', s => { s.routes['/'] = () => s.page('Create Next App'); }, 'missing', 'still the template'],
  ['no page description', s => { s.routes['/'] = () => s.page('Home page of the shop', { desc: '' }); }, 'missing', 'no page description on /'],
  ['favicon.ico is a renamed PNG', s => { s.routes['/favicon.ico'] = () => png(48, 48); }, 'missing', 'favicon.ico is really a PNG file'],
  ['an icon named PNG is really a JPEG', s => { s.routes['/icon-192.png'] = () => jpeg(1220, 1220); }, 'missing', 'an icon named PNG is really a JPEG'],
  ['the only icon is an SVG', s => { delete s.routes['/favicon.ico']; s.routes['/'] = () => s.page('Home page of the shop').replace(/<link rel="icon"[^>]*>\n/g, '').replace('<link rel="apple', '<link rel="icon" type="image/svg+xml" href="/icon.svg">\n<link rel="apple'); s.routes['/icon.svg'] = () => svg; }, 'missing', 'the only tab icon is an SVG'],
  ['no tab icon at all', s => { delete s.routes['/favicon.ico']; s.routes['/'] = () => s.page('Home page of the shop').replace(/<link rel="icon"[^>]*>\n/g, ''); }, 'missing', 'no tab icon Google can show'],
  ['no iPhone icon', s => { s.routes['/'] = () => s.page('Home page of the shop').replace(/<link rel="apple-touch-icon"[^>]*>\n/, ''); }, 'missing', 'no iPhone home-screen icon'],
  ['a made-up address answers 200', s => { s.soft404 = true; }, 'missing', 'a made-up address answers 200'],
  ['robots.txt shuts everyone out', s => { s.routes['/robots.txt'] = () => 'User-agent: *\nDisallow: /\n'; }, 'missing', 'stay out of the whole site'],
  ['robots.txt missing', s => { delete s.routes['/robots.txt']; }, 'missing', 'robots.txt is missing'],
  ['sitemap missing', s => { delete s.routes['/sitemap.xml']; }, 'missing', 'sitemap.xml is missing'],
  ['a page in the sitemap is broken', s => { s.routes['/blog/a'] = () => 500; }, 'missing', 'does not load: /blog/a'],
  ['starter files left public', s => { s.routes['/vercel.svg'] = () => svg; }, 'look-only', 'starter-template files are still public: /vercel.svg'],
  ['share tags pushed past the first 300 KB', s => { s.routes['/'] = () => s.page('Home page of the shop').replace('<head>', '<head><style>' + 'a'.repeat(310 * 1024) + '</style>'); }, 'missing', 'first 300 KB only'],
  ['a preview is checked on its own files, not the real domain', s => { for (const p of ['/', '/pricing', '/blog/a']) { const t = { '/': 'Home page of the shop', '/pricing': 'Pricing', '/blog/a': 'A blog post' }[p]; s.routes[p] = () => s.page(t, { path: p, site: 'https://real-domain.invalid', image: 'https://real-domain.invalid/og.png' }); } s.routes['/sitemap.xml'] = () => '<urlset><url><loc>https://real-domain.invalid/</loc></url><url><loc>https://real-domain.invalid/pricing</loc></url><url><loc>https://real-domain.invalid/blog/a</loc></url></urlset>'; }, 'clean', ''],
  ['a big site is sampled by kind of page', s => { let xml = '<urlset>'; for (let i = 0; i < 100; i++) { for (const sec of ['guides', 'shop']) { const p = `/${sec}/item-${i}`; s.routes[p] = () => s.page(`${sec} ${i}`, { path: p, noImage: sec === 'shop' }); xml += `<url><loc>${origin}${p}</loc></url>`; } } s.routes['/sitemap.xml'] = () => xml + '</urlset>'; }, 'missing', 'no share image on /shop/item-'],
];

let failed = 0;
const fail = (name, why, r) => { failed++; console.log(`FAIL  ${name}: ${why}\n      missing=${JSON.stringify(r?.missing)}\n      look=${JSON.stringify(r?.look)}`); };
for (const [name, breakIt, where, words] of cases) {
  site = goodSite(origin); breakIt(site);
  const r = await checkSite(origin, { siteHosts: new Set() });
  if (r.error) { fail(name, 'could not check: ' + r.error, r); continue; }
  if (where === 'clean') { if (r.missing.length || r.look.length) fail(name, 'expected nothing reported', r); else console.log(`ok    ${name}`); continue; }
  const inMissing = r.missing.some(m => m.includes(words)), inLook = r.look.some(m => m.includes(words));
  if (where === 'missing' && !inMissing) fail(name, `expected MISSING to say "${words}"`, r);
  else if (where === 'look-only' && (!inLook || r.missing.length)) fail(name, `expected only a note saying "${words}"`, r);
  else console.log(`ok    ${name}`);
}

// Which other addresses count as the site being checked (found on a real preview, 26 Dec 2026:
// the page named its image on the branch alias, a second vercel.app address behind the login).
const same = [
  ['a preview and its branch alias', 'app-abc123-team.vercel.app', 'app-git-fix-x-team.vercel.app', new Set(), true],
  ['a preview and the real domain from its canonical link', 'app-abc123-team.vercel.app', 'example.com', new Set(['example.com']), true],
  ['a preview and an unrelated image host', 'app-abc123-team.vercel.app', 'cdn.example.net', new Set(['example.com']), false],
  ['the real domain and a vercel.app address', 'example.com', 'app-abc123-team.vercel.app', new Set(), false],
  ['the same address', 'example.com', 'example.com', new Set(['example.com']), false],
];
for (const [name, a, b, hosts, want] of same) {
  if (isSameSite(a, b, hosts) !== want) { failed++; console.log(`FAIL  same site? ${name}: expected ${want}`); } else console.log(`ok    same site? ${name}: ${want}`);
}

// A header given on the command line reaches the checked site (a preview's bypass header).
site = goodSite(origin); requireHeader = 'x-test-pass';
let r = await checkSite(origin, { siteHosts: new Set() });
if (!r.error) fail('a locked site without the header', 'expected it to be refused', r); else console.log('ok    a locked site without the header is reported as not checked');
r = await checkSite(origin, { siteHosts: new Set(), headers: { 'x-test-pass': '1' } });
if (r.error || r.missing.length) fail('a locked site with the header', 'expected a clean pass', r); else console.log('ok    a locked site with the header passes');
requireHeader = null;

// The command itself: exit code 0 when clean, 1 when something is missing.
const script = fileURLToPath(new URL('./site-basics.mjs', import.meta.url));
site = goodSite(origin);
const run = () => new Promise(res => { const c = spawn(process.execPath, [script, origin]); let out = ''; c.stdout.on('data', d => out += d); c.on('close', code => res({ code, out })); });
let c = await run();
if (c.code !== 0 || !c.out.includes('RESULT: 0 missing')) { failed++; console.log('FAIL  command on a clean site: exit ' + c.code + '\n' + c.out); } else console.log('ok    command exits 0 on a clean site');
delete site.routes['/apple.png']; site.routes['/'] = () => goodSite(origin).page('Home page of the shop').replace(/<link rel="apple-touch-icon"[^>]*>\n/, '');
c = await run();
if (c.code !== 1 || !c.out.includes('MISSING  no iPhone home-screen icon')) { failed++; console.log('FAIL  command on a site with a gap: exit ' + c.code + '\n' + c.out); } else console.log('ok    command exits 1 and names the gap');

server.close();
console.log(failed ? `\n${failed} FAILED` : `\nall ${cases.length + same.length + 4} checks passed`);
process.exitCode = failed ? 1 : 0;
