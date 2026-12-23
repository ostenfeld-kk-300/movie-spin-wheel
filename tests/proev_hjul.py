#!/usr/bin/env python3
"""Prøve af hjul, lyd og effekter i en rigtig browser (Playwright).

Kør: /home/kiwimarc/kiwi-webmaster/.venv/bin/python filmhjul/tests/proev_hjul.py
Skriver OK og afslutter med 0, ellers fejlene og afslutter med 1.
"""
import functools
import http.server
import random
import sys
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

RODEN = Path(__file__).resolve().parent.parent
WEB = RODEN / "web"
SKAERM = Path(__file__).resolve().parent / "skaermbilleder"

fejl = []


def kraev(betingelse, tekst):
    if not betingelse:
        fejl.append(tekst)


class Stille(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def start_server():
    handler = functools.partial(Stille, directory=str(WEB))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    traad = threading.Thread(target=server.serve_forever, daemon=True)
    traad.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def aabn(browser, url, bredde=900, hoejde=900, **kw):
    ctx = browser.new_context(viewport={"width": bredde, "height": hoejde}, device_scale_factor=1, **kw)
    side = ctx.new_page()
    side.on("console", lambda m: fejl.append(f"konsol {m.type}: {m.text}") if m.type in ("error", "warning") else None)
    side.on("pageerror", lambda e: fejl.append(f"sidefejl: {e}"))
    side.goto(url + "/hjul-demo.html")
    side.wait_for_function("window.demo && window.demo.klar === true", timeout=10000)
    return ctx, side


SPIN = """async ([id, ms]) => {
  try { await demo.hjul.spin(id, ms == null ? {} : {varighedMs: ms}); return demo.hjul.feltVedViser(); }
  catch (e) { return 'FEJL:' + e.message; }
}"""


def proev_normal(browser, url):
    ctx, side = aabn(browser, url)

    # 3. tegn med 0, 1, 2, 3, 16 og 24 felter
    for n in (0, 1, 2, 3, 16, 24):
        antal = side.evaluate("n => demo.saetAntal(n)", n)
        kraev(antal == n, f"saetFelter({n}) gav {antal} felter")
        side.wait_for_timeout(60)
        ved = side.evaluate("demo.hjul.feltVedViser()")
        kraev((ved is None) == (n == 0), f"feltVedViser() ved {n} felter: {ved!r}")
        side.screenshot(path=str(SKAERM / f"hjul-{n}-felter.png"))

    # tekst med meget lang titel og tomme felter må ikke fejle
    side.evaluate("""() => demo.hjul.saetFelter([
      {id: 'a', tekst: 'X'.repeat(400), plakat: null},
      {id: 'b', tekst: '', plakat: 'data:image/png;base64,AAAA'},
      {id: 'c', tekst: 'Æblerød øl å', plakat: 'data:image/svg+xml;utf8,not-an-image'}])""")
    side.wait_for_timeout(200)

    # 4. mindst 60 spin mod tilfældige vindere
    rnd = random.Random(7)
    spin_ok = 0
    for i in range(66):
        n = rnd.choice([1, 2, 3, 3, 16, 24, 24, 16, 5])
        side.evaluate("n => demo.saetAntal(n)", n)
        if n == 5:
            side.evaluate("() => demo.saetAntal(5)")
        vinder = f"tt{1000000 + rnd.randrange(n)}"
        ved = side.evaluate(SPIN, [vinder, 40])
        if ved == vinder:
            spin_ok += 1
        else:
            fejl.append(f"spin {i}: {n} felter, vinder {vinder}, viser {ved!r}")
    kraev(spin_ok == 66, f"kun {spin_ok} af 66 spin landede rigtigt")

    # 5. afvisning ved ukendt id og ved spin under spin; saetFelter og tilpas under spin
    side.evaluate("() => demo.saetAntal(16)")
    ukendt = side.evaluate(SPIN, ["findes-ikke", 40])
    kraev(isinstance(ukendt, str) and ukendt.startswith("FEJL:"), f"ukendt id blev ikke afvist: {ukendt!r}")
    res = side.evaluate("""async () => {
      const h = demo.hjul;
      const f = h.felter[3].id;
      const foerste = h.spin(f, {varighedMs: 400}).then(() => 'ok', e => 'FEJL:' + e.message);
      const spinnerNu = h.spinner;
      let anden = 'ingen afvisning';
      try { await h.spin(f, {varighedMs: 400}); } catch (e) { anden = 'afvist'; }
      h.tilpas();
      const r1 = await foerste;
      // saetFelter midt i et spin
      const tredje = h.spin(f, {varighedMs: 400}).then(() => 'ok', e => 'afbrudt:' + (e.afbrudt === true));
      await new Promise(r => setTimeout(r, 80));
      demo.saetAntal(24);
      const r3 = await tredje;
      const spinnerEfter = h.spinner;
      // stop() uden spin og under spin
      h.stop();
      const g = h.felter[0].id;
      const fjerde = h.spin(g, {varighedMs: 400}).then(() => 'ok', e => 'afbrudt:' + (e.afbrudt === true));
      await new Promise(r => setTimeout(r, 60));
      h.stop();
      const r4 = await fjerde;
      // nyt spin virker efter afbrydelse
      await h.spin(g, {varighedMs: 40});
      return {spinnerNu, anden, r1, r3, spinnerEfter, r4, efter: h.feltVedViser() === g};
    }""")
    kraev(res["spinnerNu"] is True, "spinner var ikke sand under spin")
    kraev(res["anden"] == "afvist", f"spin under spin: {res['anden']}")
    kraev(res["r1"] == "ok", f"første spin: {res['r1']}")
    kraev(res["r3"] == "afbrudt:true", f"saetFelter under spin: {res['r3']}")
    kraev(res["spinnerEfter"] is False, "spinner stadig sand efter saetFelter")
    kraev(res["r4"] == "afbrudt:true", f"stop() under spin: {res['r4']}")
    kraev(res["efter"] is True, "spin efter stop() landede ikke rigtigt")

    # lyd: kald før og efter aktiver må ikke kaste
    lyd = side.evaluate("""() => { const l = demo.lyd; const r = [];
      for (const m of ['tik','spinStart','fanfare','klik']) { try { l[m](); r.push(m + ' ok'); } catch (e) { r.push(m + ' FEJL ' + e.message); } }
      l.aktiver();
      for (const m of ['tik','spinStart','fanfare','klik']) { try { l[m](); r.push(m + ' ok'); } catch (e) { r.push(m + ' FEJL ' + e.message); } }
      l.lydloes = true; const gemt = localStorage.getItem('filmhjul.lydloes'); l.fanfare(); l.lydloes = false;
      return {r, gemt, efter: localStorage.getItem('filmhjul.lydloes')}; }""")
    kraev(all(x.endswith(" ok") for x in lyd["r"]), f"lyd: {lyd['r']}")
    kraev(lyd["gemt"] == "1" and lyd["efter"] == "0", f"lydloes huskes ikke: {lyd}")

    # konfetti og glimt: lag oprettes og ryddes
    kon = side.evaluate("""async () => {
      const foer = document.querySelectorAll('canvas').length;
      demo.konfetti({varighedMs: 400, antal: 60});
      const under = document.querySelectorAll('canvas').length;
      await new Promise(r => setTimeout(r, 1200));
      const efter = document.querySelectorAll('canvas').length;
      demo.glimt(document.getElementById('hjul-scene')); demo.glimt(null);
      return {foer, under, efter};
    }""")
    kraev(kon["under"] == kon["foer"] + 1, f"konfetti lavede ikke et lag: {kon}")
    kraev(kon["efter"] == kon["foer"], f"konfetti ryddede ikke op: {kon}")

    # tilpas ved forskellige bredder
    for b in (280, 360, 500, 800):
        side.evaluate("b => { document.getElementById('ramme').style.width = b + 'px'; }", b)
        side.evaluate("() => demo.saetAntal(24)")
        side.wait_for_timeout(150)
        px = side.evaluate("() => demo.hjul.canvas.width")
        kraev(abs(px - b) <= 2, f"canvas er {px} px ved bredde {b}")
        side.screenshot(path=str(SKAERM / f"hjul-24-felter-{b}px.png"))

    # 7. skærmbilleder
    side.evaluate("() => { document.getElementById('ramme').style.width = ''; demo.saetAntal(16); }")
    side.wait_for_timeout(300)
    side.screenshot(path=str(SKAERM / "hjul-hvile.png"))
    side.evaluate("() => { window.__p = demo.hjul.spin(demo.hjul.felter[5].id, {varighedMs: 3000}); }")
    side.wait_for_timeout(700)
    side.screenshot(path=str(SKAERM / "hjul-midt-i-spin.png"))
    side.evaluate("() => window.__p")
    side.wait_for_timeout(350)
    kraev(side.evaluate("demo.hjul.feltVedViser()") == "tt1000005", "midt-i-spin-prøven landede forkert")
    side.screenshot(path=str(SKAERM / "hjul-landet.png"))
    ctx.close()

    # smal skærm
    ctx, side = aabn(browser, url, bredde=360, hoejde=700)
    side.evaluate("""async () => { await demo.hjul.spin(demo.hjul.felter[2].id, {varighedMs: 40}); }""")
    side.wait_for_timeout(500)
    side.screenshot(path=str(SKAERM / "hjul-smal.png"))
    bredde = side.evaluate("document.getElementById('hjul').getBoundingClientRect().width")
    kraev(bredde <= 360, f"hjulet er {bredde} px bredt i en 360 px skærm")
    ctx.close()


def proev_reduceret(browser, url):
    ctx, side = aabn(browser, url, reduced_motion="reduce")
    res = side.evaluate("""async () => {
      const antalFoer = document.querySelectorAll('canvas').length;
      demo.konfetti();
      const antalEfter = document.querySelectorAll('canvas').length;
      const id = demo.hjul.felter[9].id;
      const t0 = performance.now();
      await demo.hjul.spin(id);
      const varighed = performance.now() - t0;
      return {antalFoer, antalEfter, varighed, landet: demo.hjul.feltVedViser() === id,
              rm: matchMedia('(prefers-reduced-motion: reduce)').matches};
    }""")
    kraev(res["rm"], "reduced motion blev ikke slået til i browseren")
    kraev(res["antalEfter"] == res["antalFoer"], f"konfetti lavede et element ved reduceret bevægelse: {res}")
    kraev(res["varighed"] <= 1800, f"spin varede {res['varighed']:.0f} ms ved reduceret bevægelse")
    kraev(res["landet"], "spin landede forkert ved reduceret bevægelse")
    side.screenshot(path=str(SKAERM / "hjul-reduceret.png"))
    ctx.close()


def main():
    SKAERM.mkdir(parents=True, exist_ok=True)
    server, url = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                proev_normal(browser, url)
                proev_reduceret(browser, url)
            except Exception as e:  # noqa: BLE001
                fejl.append(f"undtagelse i prøven: {type(e).__name__}: {e}")
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
    if fejl:
        print("FEJL:")
        for f in fejl[:40]:
            print(" -", f)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
