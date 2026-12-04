import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { accessSync, readFileSync } from "node:fs";

import { writeEvidence } from "./benchmark-browser-evidence.mjs";

export async function probeBrowser(chromium) {
  assert.match(chromium.executablePath(), /\/chromium-1200\//);
  accessSync(chromium.executablePath());

  const faces = [
    { id: "regular", weight: "400", asset: "GT-America-Standard-Regular.otf" },
    { id: "bold", weight: "700", asset: "GT-America-Standard-Bold.otf" },
  ].map(({ id, weight, asset }) => {
    const bytes = readFileSync(`src/assets/fonts/${asset}`);
    return {
      id,
      weight,
      data: bytes.toString("base64"),
      sha256: createHash("sha256").update(bytes).digest("hex"),
    };
  });

  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.setContent(`
      <span id="system" style="font-family:sans-serif">Víkingur 0123456789</span>
      <span id="regular" style="font:400 24px 'GT America',sans-serif">Víkingur 0123456789</span>
      <span id="bold" style="font:700 24px 'GT America',sans-serif">Víkingur 0123456789</span>
    `);
    const loaded = await page.evaluate(
      async (faces) => {
        const results = {};
        for (const { id, weight, data } of faces) {
          try {
            const face = new FontFace(
              "GT America",
              `url(data:font/otf;base64,${data})`,
              {
                weight,
              },
            );
            document.fonts.add(await face.load());
            results[id] = face.status === "loaded";
          } catch {
            results[id] = false;
          }
        }
        document.body.getBoundingClientRect();
        await document.fonts.ready;
        return results;
      },
      faces.map(({ id, weight, data }) => ({ id, weight, data })),
    );

    const cdp = await page.context().newCDPSession(page);
    await cdp.send("DOM.enable");
    await cdp.send("CSS.enable");
    const { root } = await cdp.send("DOM.getDocument");
    const fonts = {};
    for (const { id, sha256 } of [{ id: "system" }, ...faces]) {
      const { nodeId } = await cdp.send("DOM.querySelector", {
        nodeId: root.nodeId,
        selector: `#${id}`,
      });
      const { fonts: platformFonts } = await cdp.send(
        "CSS.getPlatformFontsForNode",
        {
          nodeId,
        },
      );
      const used = platformFonts
        .map(({ familyName, postScriptName, isCustomFont, glyphCount }) => ({
          familyName,
          postScriptName,
          isCustomFont,
          glyphCount,
        }))
        .sort((a, b) =>
          JSON.stringify(a).localeCompare(JSON.stringify(b), "en"),
        );
      fonts[id] = { used, ...(sha256 && { sha256, loaded: loaded[id] }) };
    }

    const webgl = await page.evaluate(() => {
      const results = {};
      for (const api of ["webgl", "webgl2"]) {
        const options =
          api === "webgl" ? { alpha: false, antialias: false } : {};
        const gl = document.createElement("canvas").getContext(api, options);
        const debug = gl?.getExtension("WEBGL_debug_renderer_info");
        results[api] = gl
          ? {
              version: gl.getParameter(gl.VERSION),
              vendor: gl.getParameter(gl.VENDOR),
              renderer: gl.getParameter(gl.RENDERER),
              unmasked: debug
                ? {
                    vendor: gl.getParameter(debug.UNMASKED_VENDOR_WEBGL),
                    renderer: gl.getParameter(debug.UNMASKED_RENDERER_WEBGL),
                  }
                : null,
              maxTextureSize: gl.getParameter(gl.MAX_TEXTURE_SIZE),
            }
          : null;
      }
      return results;
    });

    const evidence = { chromium: browser.version(), fonts, webgl };
    writeEvidence("render", evidence);
    console.log("Chromium rendering probe", JSON.stringify(evidence));
    assert.equal(evidence.chromium, "143.0.7499.4");
    assert.ok(webgl.webgl && webgl.webgl2, "Chromium needs WebGL 1 and 2");
    assert.ok(
      fonts.system.used.some((font) => font.glyphCount > 0),
      "Missing system font",
    );
    for (const id of ["regular", "bold"]) {
      assert.ok(
        fonts[id].loaded &&
          fonts[id].used.some(
            (font) => font.isCustomFont && font.glyphCount > 0,
          ),
        `GT America ${id} did not render`,
      );
    }
  } finally {
    await browser.close();
  }
}
