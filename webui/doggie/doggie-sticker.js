/* <doggie-sticker> — freestanding die-cut dog sticker (no card).
 * Usage:
 *   <script src="doggie-sticker.js"></script>
 *   <doggie-sticker></doggie-sticker>
 */
(() => {
  "use strict";

  const SCRIPT_BASE = (() => {
    const s = document.currentScript;
    if (s && s.src) return new URL(".", s.src).href;
    return new URL(".", location.href).href;
  })();

  const CSS = `:host {
  --brass-hi: #f0c998;
  --mono: "IBM Plex Mono", ui-monospace, "SFMono-Regular", Menlo, monospace;
  --sad-mask: url("data:image/png;base64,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");
  --happy-mask: url("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAQAAAAEACAYAAABccqhmAAAQKklEQVR42u2debAVxRXGeew7IoqCiRsiBlTQvIgaTERFKTAYI4qJuKNJiSuIWxZQK5ZraaIWEjRGUHDFnVIMIqJBcUOJoAaFSIiiCAKygyenM03ygPd4d5me6Zn+/aq+v5Q7d96c77szPd2n64hIHYRQmOKPgBABgBAiABBCBABCiABACBEACCECAOVZe6kuVd2mmq6aYXW36lpVD/5GBECI2k11meoh1duqBaqnVaNVvXNwfu1Ud6qWyrZZrRqjaktNEAB5Vz3V4aopqo21GOM1VR9V4yI+v4mqpTXTnqrjVMNUN6juUE1VLVT9XfW8apTqZdVnqg3b0Br7/42zv+Y9VTuomqkaVDl+hQ22P1pjF8NM1ZGq+tQJAZBHtbS3vcUyTXVQNZ9nzNZGdaBqkOo+GxofSzKsV72rek51sepHqsGqL8v83LGqVtQLAZAnbaeaUIYplqlOtJ/VxRruftUH9tc5b5hHodbUDQGQl19+Y/5vyzTFN6oXVEskDJ62wUkNEQCZVXPVkwKl8qwNUGqJAMiczGDWRDxcNpMIAQIgixqMd2O9E+BxgADIjE62A3fAwCABEJg62HftED/XYiwCwGe1te/twQ3mTcq/7MDqORLNgWgq0ZwITEcApD7o9ygeTZxZqhtV/VW7SjQ7EQMSAIlpe1U3ieb1Q7p8oXpDounPrC0gAJzoO6peqkskmrb6iWo53vOO+aqhvD0gAOJQQ9W5Es17N6P76/BXZlhgFzDxaEAAFK0GdvXebHyUeeapjsGYBECh6ijRght+7fODuXs7FnMSANtShV3vPhe/5JLFqn4YlACoSSNUK/FJ7kOgEpMSAFt267lGog44kH9M85QWGJUA2DTYh/nD43KMSgCYGXxXS9TiCsJiqZ1KjGEDDoA+mD9oumPWsANgDh4ImgGYNdwAGEj9Mw6AWcMMgPq2Fz0QABg2wADYW/U19U8AYNYwA6BHCbvXQP44A7OGGQADqH1gc1ICAMJlDduQEQAQLrcI/QSDDYBKFv0EzYdC27CgA2DPgPbZg605FZMyEWgKPgiSZ1SNMCkBcAReCI7PJZoDgkkJgP/qZTwRDBsl2lAEgxIAmw0GMiEoHC7DnATAlj0AB/JGIBgW2h2EMCkBsNXKwFX4IwjGSNQCDqMSAP/TRfgiGEzQH4pJCYBNaq/6J74ICrOtW12MSgDUsTvLQliYbcZ3wKgEgHkWnIAfguQ8jEoA7CJMCQ6VL4W9AYIPgBH4IGguxKxhB8B7eCBoHsGs4QbAT6h/HgOEZcHBBsBY6h+USzBseAHQRrWI2geJFoSxPDiwADhNotVhAOtUvTBtOAHQUDWduocqXIVpwwmArqrl1DxUYYr9YcC8AQTAYOodtsCsBWmHcfMfAA1UD1PvUA1nYdz8B0AXiTaEANiSF+wPBAbOcQCcQp2D1NwtiLUBOQ4As/LveeochLUBQQZAB+obauFZzJvfADiK+oZamIl58xsAw6hvqIW1qmYYOJ8BMJ76hlrYoOqOgfMZAB9R31AAV2Pg/AXATsLmH1D4OADzAXIWAINU31LbUACmR2RHTJyvABhNXUOBmB+Kfpg4XwEwmbqGIhiOifMTAK1U86lpKIKRmDg/AbC3ajE1DUXwtqoxRs5HAPSi/RcUyXrV4Rg5HwFwGfUMJTAUI2c/AJqoZlDLUAJPqCowc7YDwLR5mkctQwl8qGqNmbMdAPtJtMADoBQYB8h4AJxMDUMZ/AIzZzcA6quepIahDO7AzNkNANPfbRY1DFLefgH1MHQ2A8Ds+rqCGoYyWMbuwdkNgHbULwjbhgUbAJ2oXYiBtzB0NgPgBGoXYmClXU+CsTMWAFdSuxADZh3JAEydvQC4hdqFmBiHqbMXAHdRtxATX6v2x9jZCoBXqVuIkXuExUGZCoBF1CzEyBxVG8ydjQBoRL1CzKxSHYS5sxEAldQrOGC8XWOCyT0PgP7UKoibVmEMBmYgAIZSq+CICRjc/wC4mToFcbdxSE9M7ncAPEadgkPelWi5OWb3NAA+oUbB8V3AEIzubwB8Ro2CuF8k1Auz+xcApoPL59QnSDKTg3bE8H4FwAGqb6hNSIhbVXUxvT8BwFbgkCTrVGdhej8CoItqKTUJCWM2n90D46cfAOdTi5ASH0nUho4ASCkAzHPYGOoQUsS8fu4ntBJPJQDMPm7vU4PgwZjAcFVjAiBZ7WX/+AA+MFV1MAFAE1AIlzWqu0PcZTjpAzZUTaPewFNeVDUlANypuUSNGwF8ZSgB4E77U1/gOV+E9CiQ9AGvo74gA1xIALjRJGoLMsB9BIAbzaO2IAP8lQCIX+0let0C4DtjCAA3LcDXU1uQAUYQAPFrEHUFGWC1ancCIH79htoC8X+L8UuZB+BGrAAEn9kg0Vb19QkAN3qbGoMEmS/R1N4PJNovUGpZHny2RHtVshbAgdoJHYBBEm/8YdaebG+f6XurzlSNrCJj+r4ScMPQpA7UWWgBBsnf0tME1JMAOI56BEl+U5D9MDkBAOFyOib3IwB60gUIUuAPmNyPANhHtYR6hISZhsn9CIAmEr2WAUiSJewD4M88gInUIySMWXtyDEZnJiCEy6UYPf0AML3XZ1OLkAK3YfT0A+CHUvt0TAAXTMfo6QfA76lDSIkZGD3dAGhHKzAgAMINgMupQUgRswq1AWZPJwDaqBZQg5Aipv6+i9mTD4AKiZZcAqTJClVXzJ58AHyf2gNPOAyzJxsAprPKS9QdEABhBsBQ22ARgAAIKAAqbPvvldQcEADhBcARwu4/4BdmO/p9Mbv7AGhsJ10A+MSnql0wu/sAOIBaAw95S1UPs7sPgL7UGghTgYMNgBHUGnjIoxidOwAIl5swejIB0FVK799Ox2AQR5uDnIDRkwkAM/vvbyVcpAdVF1Kr4IBFEm0NhtkTmgfQQ4rr/PO4DY6mqsnUK8TM7Zg8+anAp6iWF3Db/6CdO1C1ccg/qFmIidWqnTF5OmsBTCvmd2q4MF9K9MagRTX/rp9ErZwByuVGDJ7ucuBWquMl6gg0VjVcda5q71r+3Z+pXSiTd2wzGkzu0b4AhagpAQBlMlPVAXNnLwDMRZtF/YKUN+13N4ydvQAw4wGvUr8gxc8hWWK7Tv9Woj0oMXbGAsB0bL2eWoYSzG/GljrXMKCMMhIA10k0YwugGB5QNcfE2Q6AXwmtw6B4zNTxHTBwtgOgcwEThgBq4l5VXUyczQBoqHqGGgYpb6Zfb0yczQDowwpAiIGXtphOjjIQAPVVT1O7EANm2vixGDlbAdCLgT+IkWftjwqGzkAAmOaMj1GzECNLVXti5mwEQHuJ+rQDxMn1mDkbATCcWgUHzI75McDcqe6lOlTVTbUrARCPnqNWwRFx9f47WvWmfbRYZbcX/0qi19adCYDSVZc9A8Eh46T8NSk31TJAbQLhVIn2wCQAilSl0O0H3PFRGY8BjWwHoQ0FTkAaSACUtugHwBWryrhFH1jkgrSVdh8MAqCIhJ1NjYK4XSB0pJTWum5uCcebo9qOAChMnSRq3ADgkotLqM3BZRzvAgKgMJ1NbUICjC6hNieVcbzPVf0lw+sRkjrQDdQmJMDLJdTmVxLPdOSdCYCaNZHahAR4v8i63C3GY7+axRBI4iCtGQAETwPgkJiPfzcBsLW6qJZRm+BhAAyJ+fgr7fRhAqCKzqEuISE+VrUsojavcPAdHsxSq7IkDjKKuoSE+EKiRTyF1uYDDr7DpxKteiUAJHo9Mo26hIQws/l6FlGbnzj6HscTAJF2VC2iLiFBehcxNrXC0Xe4tgSvVNjpxX9RPW/vZiar7pdorkHdLAZAN+oRPA2Aox02pn1KCl+YVGF3zJ5YQAPU72UtAE6iHsHTADjD4Xd4V9WswO8xqIi75NlxNydxHQDXUI/gaQDc4vA7mNeBbaSwN2Rri/zsUbZjUSYCYDT1CB4GgFmdOsPx92hby3f4ZYkNckxg7JOFADCDFtOpR0iYowuozd1V/04pAOpa868u47PHZiEA6tmRTADxbB5ApW0gkkYAHKFaI55sjup6ByCAJJlf4LN37wS+S3UBsKttJCIxzHc4yPcA6Eg9gvi5FmBYAt+lsprjPhXj55/pewAMoB7B0wB4PIHv8ql9v7/pmMcU2XewNs73PQBoAgI+BkBr+/8lwWT7KNxQ9UrMn+19ADxBPYKHAXC4JLt78QnWrBtDC4C51CN4GABDEv5OZtBvgYPP9T4AeAUISXO/1P5malIOztPcTfyIAADYnJtqqclmCUwASurRohMBACBFvRrrkJPznCOezwQ0o56LqUfwLAAuD+RRJ/UAMHu0fUM9gmcB8HpOznOI7wFwpMNmCwClBEAviXciTpr09T0ATqMWwbMAuCNH50kAABQRAOb132sS9iaoBAAEGwD7Sb42pxnmewB0l/IaHgDEGQB35uw8vX8E6CqltTsCiDsAzISZJTk7zw6+B8APxH3HFYBCAmBwzs7xTYk2NfE6AMwKqG+pR0g5AFqoZubsHN9TNeURAGBrBm9RhwNzep7H+x4A2+XwuQv85wnZvPvuhzk9z0ey0BWYxUCQNAtVu8j/u+/mlWkEAMDWmHbbR0k0SPZGjs9zbRYCYCr1CCk9Bpwi8bfg8olFWQiAcdQipMBnqnk5P8cpWQiAK6lFACeMzEIAHMV1AnDCOVkIgFO5TgBOODALAXAv1wlAgpwKfIBqOdcKIHZOjNOrLsxvWi9P5zoBxI5patLc9wC4mOsEEDumn+FJcfs1bvPvIW62QQIIndfjXAXoIgAaqMZznQCc/Pr/3MV4XZwf9jOhBwCAC16xP7DeBkA9yf/0S4A0WGc32qnjcwB0z9GmCwA+cbuqwvcAuJHrBBA7H6t2djhZrw4r/wD8vfU/zqX54wyAuVwvgFi5S6K2ZpkIgPlcL4DYmOH61p8AAPCTFap9kzB/nAHwFNcNoGzMdnqnJ2X+OANgFNcOoGwGicNXfi4D4KfCLECAcnhRHM32SyIAdlet5xoClMxtSZs/7rUAL3INAUpmSNYDoA/XEKAkzE7ah2Q9AFpJ1JMdAIpjljhY659GQ5CruJYARWEGz89Lw/wuAqCbRPuzAUBhvKBqlJcAaGobFwKAFNToo01a5nfVFPQCriuAFLLF905pmt9VALRWzeH6AtTIS6od0za/y41B+km0nhkAZKudfdv6YH7XW4Pdw7UG2IypvvzyJxEA29tbHYDQWau6QVIe8Es6AIxaqK5QLZXsvZvdKFGj0+q0kcVPUGAdmeYePSSB7j4+BsAmNVH1Vf1Jot4BC2LWGxJtSvJribYmK0f9VZX2O9d0Pi1VB6tOi+F4RsNUY+wdU23nuliijVfXsADLOStVy+zf+mvVwm3U30Oqt1STJNoZ+2RVRx9Nn0YAoPjUXqKOMYepeqsGFKizVLeqHpZo5dlFVf7bQHuLOt7+YvmuCaqbVWds43x/pxpZzb+dWs351yTzQ9BF9WNVJ1XDvNUThkIoYPFHQIgAQAgRAAghAgAhRAAghAgAhFBe9R9UhNNqx0vhAwAAAABJRU5ErkJggg==");
  --s: 1;
  --nx: 0;
  --ny: 0;
  --rx: 0deg;
  --ry: 0deg;
  --pet-rock: 0;
  --pet-lift: 0;
  --pet-glow: 0;

  display: block;
  position: relative;
  width: min(100%, var(--doggie-sticker-width, 320px));
  aspect-ratio: 1;
  isolation: isolate;
  color: #f3e8d8;
  font-family: var(--mono);
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
  text-rendering: optimizeLegibility;
}

*,
*::before,
*::after {
  box-sizing: border-box;
}
button {
  margin: 0;
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  -webkit-tap-highlight-color: transparent;
}
img,
svg {
  display: block;
}
img {
  -webkit-user-drag: none;
  user-select: none;
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip: rect(0 0 0 0);
  clip-path: inset(50%);
  white-space: nowrap;
  border: 0;
}
.stage {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  perspective: 1500px;
  perspective-origin: 50% 48%;
}
.ground-shadow {
  position: absolute;
  left: 50%;
  top: calc(50% + var(--card-h, 521px) * 0.53);
  z-index: 1;
  width: calc(var(--card-h, 521px) * 0.64);
  height: calc(var(--card-h, 521px) * 0.072);
  border-radius: 50%;
  background: radial-gradient(ellipse at center, rgba(0, 0, 0, 0.78) 0%, rgba(0, 0, 0, 0.46) 35%, transparent 72%);
  filter: blur(10px);
  opacity: calc(0.96 - var(--ny) * 0.13);
  transform: translate(-50%, -50%) translateX(calc(var(--nx) * -25px)) rotate(calc(var(--nx) * -2.4deg));
  pointer-events: none;
}
.float,
.tilt,
.spinner {
  width: 100%;
  height: 100%;
  transform-style: preserve-3d;
}
.float {
  animation: float 7.5s ease-in-out infinite;
}
.tilt {
  transform: rotateX(var(--rx)) rotateY(var(--ry));
  will-change: transform;
}
.sticker-rig {
  position: relative;
  z-index: 3;
  width: 100%;
  height: 100%;
  transform-style: preserve-3d;
}

.sticker {
  position: relative;
  z-index: 3;
  width: 100%;
  height: 100%;
  aspect-ratio: 1;
  font-family: var(--mono);
  font-size: calc(16px * var(--s));
  line-height: 1.2;
  transform:
    rotate(calc(var(--pet-rock) * 1deg))
    translateY(calc(var(--pet-lift) * -0.16em));
  pointer-events: none;
  will-change: transform;  -webkit-backface-visibility: hidden;
  backface-visibility: hidden;
}

.sticker-back {
  position: absolute;
  inset: 0;
  z-index: 2;
  transform: rotateY(180deg) translateZ(0.5px);
  -webkit-backface-visibility: hidden;
  backface-visibility: hidden;
  pointer-events: none;
  filter:
    drop-shadow(0 0.36em 0.42em rgba(46, 24, 10, 0.34))
    drop-shadow(0 0.08em 0.07em rgba(46, 24, 10, 0.24));
}

.sticker-back__sad,
.sticker-back__happy {
  position: absolute;
  inset: 0;
  background:
    repeating-linear-gradient(102deg, rgba(120, 104, 84, 0.04) 0 1px, transparent 1px 4px),
    linear-gradient(115deg, rgba(255, 255, 255, 0) 28%, rgba(255, 255, 255, 0.5) 44%, rgba(255, 255, 255, 0) 60%),
    radial-gradient(120% 100% at calc(32% + var(--nx) * 24%) calc(28% + var(--ny) * 24%), #fffefb 0%, #f6f1e8 52%, #ddd4c4 100%);
  -webkit-mask-image: var(--back-mask);
  mask-image: var(--back-mask);
  -webkit-mask-mode: alpha;
  mask-mode: alpha;
  -webkit-mask-size: contain;
  mask-size: contain;
  -webkit-mask-position: center;
  mask-position: center;
  -webkit-mask-repeat: no-repeat;
  mask-repeat: no-repeat;
}

.sticker-back__sad {
  --back-mask: var(--sad-mask);
}

.sticker-back__happy {
  --back-mask: var(--happy-mask);
}


.sticker__img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: contain;
  pointer-events: none;
  filter:
    drop-shadow(0 0.36em 0.42em rgba(46, 24, 10, 0.34))
    drop-shadow(0 0.08em 0.07em rgba(46, 24, 10, 0.24));
}
.sticker__img--sad {
  opacity: 1;
}
.sticker__img--happy {
  opacity: 0;
}
:host([data-mood="happy"]) .sticker__img--sad {
  opacity: 0;
}
:host([data-mood="happy"]) .sticker__img--happy {
  opacity: 1;
}
:host(.is-peeling) .sticker__img--happy {
  opacity: 1;
  -webkit-mask-image: linear-gradient(135deg, #000 0 calc(var(--peel, 1) * 100%), transparent calc(var(--peel, 1) * 100%) 100%);
  mask-image: linear-gradient(135deg, #000 0 calc(var(--peel, 1) * 100%), transparent calc(var(--peel, 1) * 100%) 100%);
  -webkit-mask-size: 100% 100%;
  mask-size: 100% 100%;
  -webkit-mask-repeat: no-repeat;
  mask-repeat: no-repeat;
}
:host(.is-peeling) .sticker__img--sad {
  -webkit-mask-image: linear-gradient(135deg, transparent 0 calc(var(--peel, 0) * 100%), #000 calc(var(--peel, 0) * 100%) 100%);
  mask-image: linear-gradient(135deg, transparent 0 calc(var(--peel, 0) * 100%), #000 calc(var(--peel, 0) * 100%) 100%);
  -webkit-mask-size: 100% 100%;
  mask-size: 100% 100%;
  -webkit-mask-repeat: no-repeat;
  mask-repeat: no-repeat;
}
.peel-flap {
  position: absolute;
  inset: 0;
  z-index: 4;
  opacity: 0;
  pointer-events: none;
  filter:
    drop-shadow(0.18em 0.26em 0.32em rgba(24, 12, 5, var(--peel-shadow-a, 0)))
    drop-shadow(0 0 0.32em rgba(24, 12, 5, var(--peel-shadow-a, 0)));
}
:host(.is-peeling) .peel-flap {
  opacity: 1;
}
.peel-paper {
  position: absolute;
  inset: 0;
  background: var(--peel-bg, transparent);
  -webkit-mask-image: var(--happy-mask);
  mask-image: var(--happy-mask);
  -webkit-mask-mode: alpha;
  mask-mode: alpha;
  -webkit-mask-size: contain;
  mask-size: contain;
  -webkit-mask-position: center;
  mask-position: center;
  -webkit-mask-repeat: no-repeat;
  mask-repeat: no-repeat;
}
:host(.is-peeling) .sticker__foil {
  opacity: 1 !important;
  transition: none;
  -webkit-mask-image: var(--foil-mask), linear-gradient(135deg, #000 0 calc(var(--peel) * 100%), transparent calc(var(--peel) * 100%) 100%);
  mask-image: var(--foil-mask), linear-gradient(135deg, #000 0 calc(var(--peel) * 100%), transparent calc(var(--peel) * 100%) 100%);
  -webkit-mask-size: contain, 100% 100%;
  mask-size: contain, 100% 100%;
  -webkit-mask-position: center, center;
  mask-position: center, center;
  -webkit-mask-repeat: no-repeat, no-repeat;
  mask-repeat: no-repeat, no-repeat;
  mask-composite: intersect;
  -webkit-mask-composite: source-in;
}
:host(.is-peeling) .sticker__foil--sad {
  -webkit-mask-image: var(--foil-mask), linear-gradient(135deg, transparent 0 calc(var(--peel) * 100%), #000 calc(var(--peel) * 100%) 100%);
  mask-image: var(--foil-mask), linear-gradient(135deg, transparent 0 calc(var(--peel) * 100%), #000 calc(var(--peel) * 100%) 100%);
}
.sticker__foil {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: linear-gradient(
    108deg,
    transparent 27%,
    rgba(255, 255, 255, 0.46) 38%,
    rgba(255, 178, 128, 0.66) 45%,
    rgba(255, 247, 196, 0.74) 50%,
    rgba(146, 225, 214, 0.56) 56%,
    rgba(255, 152, 180, 0.56) 62%,
    transparent 77%
  );
  background-size: 270% 100%;
  background-position: calc(50% + var(--nx) * 42%) 50%;
  mix-blend-mode: soft-light;
  opacity: 1;
  -webkit-mask-image: var(--foil-mask);
  mask-image: var(--foil-mask);
  -webkit-mask-mode: alpha;
  mask-mode: alpha;
  -webkit-mask-size: contain;
  mask-size: contain;
  -webkit-mask-position: center;
  mask-position: center;
  -webkit-mask-repeat: no-repeat;
  mask-repeat: no-repeat;
}
.sticker__foil--sad {
  --foil-mask: var(--sad-mask);
}
.sticker__foil--happy {
  --foil-mask: var(--happy-mask);
  opacity: 0;
}
:host([data-mood="happy"]) .sticker__foil--sad {
  opacity: 0;
}
:host([data-mood="happy"]) .sticker__foil--happy {
  opacity: 1;
}
.pet-zone {
  position: absolute;
  left: 22.5%;
  top: 5.2%;
  z-index: 5;
  width: 54%;
  height: 29%;
  border-radius: 50%;
  outline: none;
  background: transparent;
  cursor: pointer;
  pointer-events: auto;
  touch-action: none;
}
:host([data-state="spinning"]) .pet-zone,
:host([data-state="happy"]) .pet-zone {
  pointer-events: none;
}
.pet-zone:focus-visible {
  outline: none;
}
.pat-meter {
  position: absolute;
  left: 50%;
  bottom: 1.6%;
  z-index: 6;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.3em;
  min-width: 4.6em;
  padding: 0.34em 0.62em 0.4em;
  border-radius: 999px;
  background: linear-gradient(180deg, #fdf8ee 0%, #efe4d2 100%);
  color: #3a2618;
  font-family: ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace;
  font-size: 0.6em;
  font-weight: 600;
  line-height: 1;
  letter-spacing: 0.04em;
  white-space: nowrap;
  box-shadow:
    0 0.45em 0.9em rgba(26, 13, 6, 0.34),
    0 0.08em 0.18em rgba(26, 13, 6, 0.25),
    inset 0 0 0 1px rgba(122, 86, 52, 0.28),
    inset 0 1px 0 rgba(255, 255, 255, 0.7);
  opacity: 0;
  transform: translate(-50%, 15%) scale(0.9);
  transform-origin: 50% 100%;
  transition: opacity 0.22s ease, transform 0.26s cubic-bezier(0.2, 0.9, 0.25, 1.15);
  pointer-events: none;
  will-change: transform, opacity;
}
.pat-meter.is-visible {
  opacity: 1;
  transform: translate(-50%, 0) scale(1);
}
.pat-meter__count {
  display: inline-flex;
  align-items: baseline;
  gap: 0.28em;
  font-variant-numeric: tabular-nums;
}
.pat-meter__count b {
  display: inline-block;
  font-size: 1.22em;
  font-weight: 700;
  color: #2c1b13;
  transform-origin: center bottom;
}
.pat-meter__total {
  opacity: 0.55;
  font-size: 0.9em;
}
.pat-meter__track {
  position: relative;
  display: block;
  width: 4.2em;
  height: 0.26em;
  border-radius: 999px;
  background: rgba(58, 38, 24, 0.14);
  overflow: hidden;
  box-shadow: inset 0 0 0 1px rgba(58, 38, 24, 0.1);
}
.pat-meter__fill {
  position: absolute;
  inset: 0 auto 0 0;
  width: 0%;
  border-radius: inherit;
  background: linear-gradient(90deg, #c99763 0%, #e6b67e 100%);
  transition: width 0.16s ease;
}
.pat-meter.is-bump .pat-meter__count b {
  animation: pat-tick 220ms cubic-bezier(0.25, 0.9, 0.3, 1.2);
}
@keyframes pat-tick {
  0% {
    transform: scale(1);
  }
  45% {
    transform: scale(1.45);
  }
  100% {
    transform: scale(1);
  }
}
@keyframes float {
  0%,
  100% {
    transform: translate3d(0, -4px, 0);
  }
  50% {
    transform: translate3d(0, 5px, 0);
  }
}
@keyframes card-spin {
  from {
    transform: rotateY(0deg);
  }
  to {
    transform: rotateY(360deg);
  }
}
@keyframes card-pop {
  0% {
    transform: translate3d(0, 0, 0) scale(1);
  }
  24% {
    transform: translate3d(0, -15px, 0) scale(1.035);
  }
  56% {
    transform: translate3d(0, -22px, 0) scale(1.045);
  }
  82% {
    transform: translate3d(0, -7px, 0) scale(1.012);
  }
  100% {
    transform: translate3d(0, 0, 0) scale(1);
  }
}
@keyframes shadow-spin {
  0%,
  100% {
    opacity: 0.95;
    filter: blur(10px);
  }
  36% {
    opacity: 0.38;
    filter: blur(19px);
  }
}
:host(.is-spinning) .spinner {
  animation: card-spin 900ms cubic-bezier(0.62, 0.02, 0.3, 1) both;
}
:host(.is-spinning) .float {
  animation: card-pop 900ms cubic-bezier(0.3, 0.7, 0.3, 1) both;
}
:host(.is-spinning) .ground-shadow {
  animation: shadow-spin 900ms ease both;
}
@media (prefers-reduced-motion: reduce) {
  .float,
  .pat-meter.is-bump .pat-meter__count b {
    animation: none !important;
  }
  .pat-meter,
  .pat-meter__fill {
    transition: none !important;
  }
  :host(.is-spinning) .spinner,
  :host(.is-spinning) .float,
  :host(.is-spinning) .ground-shadow {
    animation: none !important;
  }
  .sticker__img,
  .sticker__foil {
    transition-duration: 0.01ms !important;
  }
}
`;

  const TEMPLATE = `
    <section class="stage" id="stage" aria-label="Doggie sticker">
      <div class="ground-shadow" aria-hidden="true"></div>

      <div class="sticker-rig" id="rig">
        <div class="float">
          <div class="tilt" id="tilt">
            <div class="spinner" id="spinner">
              <div class="sticker" id="sticker">
                <img class="sticker__img sticker__img--sad" id="sadImg" width="568" height="568" alt="Die-cut sticker of a sad, dog-eared girl in a grey sweater" draggable="false">
                <img class="sticker__img sticker__img--happy" id="happyImg" width="568" height="568" alt="Die-cut sticker of the dog-eared girl grinning with a bone in her mouth" aria-hidden="true" draggable="false">
                <span class="sticker__foil sticker__foil--sad" aria-hidden="true"></span>
                <span class="sticker__foil sticker__foil--happy" aria-hidden="true"></span>

                <button class="pet-zone" id="petZone" type="button" data-progress="0" aria-label="Pat her head"></button>
                <span class="pat-meter" id="patMeter" aria-hidden="true">
                  <span class="pat-meter__count"><b id="patCount">0</b><span class="pat-meter__total">/ 13</span></span>
                  <span class="pat-meter__track"><i class="pat-meter__fill" id="patFill"></i></span>
                </span>
                <span class="peel-flap" aria-hidden="true">
                  <span class="peel-paper"></span>
                </span>
              </div>
              <div class="sticker-back" aria-hidden="true">
                <span class="sticker-back__sad"></span>
                <span class="sticker-back__happy"></span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <p class="sr-only" id="status" role="status" aria-live="polite"></p>
  `;

  function initSticker(host) {
    const root = host.shadowRoot;
    const rig = root.getElementById("rig");
    const spinner = root.getElementById("spinner");
    const petZone = root.getElementById("petZone");
    const patMeter = root.getElementById("patMeter");
    const patCount = root.getElementById("patCount");
    const patFill = root.getElementById("patFill");
    const sadImg = root.getElementById("sadImg");
    const happyImg = root.getElementById("happyImg");
    const statusEl = root.getElementById("status");

    const FINE = window.matchMedia("(hover: hover) and (pointer: fine)");
    const COARSE = window.matchMedia("(pointer: coarse)");
    const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)");

    const MAX_YAW = 26;
    const MAX_PITCH = 20;
    const SPIN_MS = 900;
    const RESET_LEAVE_MS = 8000;
    const TOUCH_HAPPY_MS = 20800;
    const KEYBOARD_HAPPY_MS = 32000;

    const PAT_STROKE_RATIO = 0.055;
    const PAT_WINDOW_MS = 8000;
    const PAT_PAUSE_MS = 700;
    const PAT_STROKES_NEEDED = 13;

    let state = "sad"; // sad | petting | spinning | happy
    let mood = "sad";

    const layout = { cx: 0, cy: 0, w: 303, h: 303 };
    const view = { tx: 0, ty: 0, x: 0, y: 0 };
    const pet = { glow: 0, glowTarget: 0, rock: 0, rockTarget: 0, lift: 0, liftTarget: 0 };
    const pointer = {
      x: 0,
      y: 0,
      type: FINE.matches ? "mouse" : "touch",
      inside: false,
      touching: false,
      overCard: false,
    };

    const pat = {
      active: false,
      pointerId: null,
      dir: 0,
      entryX: 0,
      refX: 0,
      lastX: 0,
      progress: 0,
      strokes: [],
      lastStrokeT: 0,
    };

    let resetTimer = null;
    let resetAt = 0;
    let peelRaf = 0;
    let peelActive = false;
    let spinSwapTimer = null;
    let spinEndTimer = null;
    let patDecayTimer = null;
    let spinToken = 0;
    let keyboardMode = false;
    let lastFrame = 0;
    let rafId = 0;
    let destroyed = false;

    const cleanups = [];
    const on = (target, type, fn, opts) => {
      target.addEventListener(type, fn, opts);
      cleanups.push(() => target.removeEventListener(type, fn, opts));
    };

    const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

    /* ----------------------------------------------------------------------
       Layout
       ---------------------------------------------------------------------- */

    function computeLayout() {
      const rect = host.getBoundingClientRect();
      layout.w = rig.offsetWidth || 303;
      layout.h = rig.offsetHeight || 303;
      layout.cx = rect.left + rect.width / 2;
      layout.cy = rect.top + rect.height / 2;
      host.style.setProperty("--card-h", `${layout.h}px`);
      host.style.setProperty("--s", (layout.w / 303).toFixed(4));
    }

    function pointOverCard(x, y) {
      return (
        Math.abs(x - layout.cx) <= layout.w * 0.57 &&
        Math.abs(y - layout.cy) <= layout.h * 0.54
      );
    }

    function updateTiltTarget() {
      if (state === "spinning" || REDUCED.matches) {
        view.tx = 0;
        view.ty = 0;
        return;
      }

      const isTouch = pointer.type === "touch";
      const active = isTouch ? pointer.touching && pointer.overCard : pointer.inside;

      if (!active) {
        view.tx = 0;
        view.ty = 0;
        return;
      }

      const fx = isTouch ? 0.8 : 0.72;
      const fy = isTouch ? 0.62 : 0.55;

      view.tx = clamp((pointer.x - layout.cx) / Math.max(layout.w * fx, 200), -1, 1);
      view.ty = clamp((pointer.y - layout.cy) / Math.max(layout.h * fy, 190), -1, 1);
    }

    /* ----------------------------------------------------------------------
       Rendering
       ---------------------------------------------------------------------- */

    function frame(now) {
      if (destroyed) return;
      const dt = Math.min(Math.max((now - lastFrame) / 1000, 0.001), 0.05);
      lastFrame = now;

      const tiltK = 1 - Math.exp(-dt * 10.5);
      view.x += (view.tx - view.x) * tiltK;
      view.y += (view.ty - view.y) * tiltK;
      if (Math.abs(view.tx - view.x) < 0.0003) view.x = view.tx;
      if (Math.abs(view.ty - view.y) < 0.0003) view.y = view.ty;

      pet.rockTarget *= Math.exp(-dt * 5.5);
      pet.liftTarget *= Math.exp(-dt * 6.5);
      if (Math.abs(pet.rockTarget) < 0.002) pet.rockTarget = 0;
      if (pet.liftTarget < 0.002) pet.liftTarget = 0;

      const patK = 1 - Math.exp(-dt * 16);
      pet.rock += (pet.rockTarget - pet.rock) * patK;
      pet.lift += (pet.liftTarget - pet.lift) * patK;

      const glowK = 1 - Math.exp(-dt * 8);
      pet.glow += (pet.glowTarget - pet.glow) * glowK;

      const yaw = -view.x * MAX_YAW;
      const pitch = view.y * MAX_PITCH;

      host.style.setProperty("--rx", `${pitch.toFixed(3)}deg`);
      host.style.setProperty("--ry", `${yaw.toFixed(3)}deg`);
      host.style.setProperty("--nx", view.x.toFixed(4));
      host.style.setProperty("--ny", view.y.toFixed(4));
      host.style.setProperty("--gx", `${(50 + view.x * 44).toFixed(2)}%`);
      host.style.setProperty("--gy", `${(50 + view.y * 44).toFixed(2)}%`);
      host.style.setProperty("--pet-rock", (pet.rock * 2.5).toFixed(3));
      host.style.setProperty("--pet-lift", pet.lift.toFixed(3));
      host.style.setProperty("--pet-glow", pet.glow.toFixed(3));

      rafId = window.requestAnimationFrame(frame);
    }

    /* ----------------------------------------------------------------------
       Mood + state
       ---------------------------------------------------------------------- */

    function refreshGlow() {
      if (state === "spinning") {
        pet.glowTarget = 0;
        return;
      }
      if (state === "happy") {
        pet.glowTarget = 0.3;
        return;
      }
      const hovering =
        petZone.classList.contains("is-hovering") || pat.active || pat.progress > 0;
      pet.glowTarget = hovering ? 0.36 + pat.progress * 0.17 : 0;
    }

    function setState(next) {
      state = next;
      host.dataset.state = next;
      refreshGlow();
    }

    function syncMoodUi(next) {
      const happy = next === "happy";
      happyImg.setAttribute("aria-hidden", String(!happy));
      sadImg.setAttribute("aria-hidden", String(happy));
      petZone.setAttribute("aria-disabled", String(happy));
      petZone.setAttribute("aria-label", happy ? "She is happy" : "Pat her head");
      petZone.dataset.progress = "0";
      clearPatMeter();
    }

    function setMood(next) {
      if (mood === next) {
        syncMoodUi(next);
        return;
      }
      mood = next;
      host.dataset.mood = next;
      syncMoodUi(next);
    }

    /* ----------------------------------------------------------------------
       Reset timers
       ---------------------------------------------------------------------- */

    function cancelReset() {
      if (resetTimer !== null) {
        window.clearTimeout(resetTimer);
        resetTimer = null;
        resetAt = 0;
      }
    }

    function scheduleReset(delay) {
      if (state !== "happy") return;
      const due = performance.now() + delay;
      if (resetTimer !== null) {
        if (due >= resetAt) return;
        window.clearTimeout(resetTimer);
      }
      resetAt = due;
      resetTimer = window.setTimeout(() => {
        resetTimer = null;
        resetAt = 0;
        if (state === "happy") resetToSad();
      }, delay);
    }

    const PEEL_MS = 760;

    function easeInOutCubic(x) {
      return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
    }

    function setPeelProgress(t) {
      const c = 1 - t;
      host.style.setProperty("--peel", c.toFixed(4));
      const envelope = t <= 0 || t >= 1 ? 0 : Math.pow(Math.sin(Math.PI * t), 0.65);
      const w = 0.125 * envelope;
      if (w > 0.002) {
        const a = Math.max(0, c - w);
        const pct = (v) => `${(v * 100).toFixed(2)}%`;
        const bg =
          `linear-gradient(135deg, ` +
          `rgba(255,253,247,0) ${pct(a)}, ` +
          `#e9dfcf ${pct(a + w * 0.03)}, ` +
          `#fffdf9 ${pct(a + w * 0.16)}, ` +
          `#ffffff ${pct(a + w * 0.32)}, ` +
          `#f8f2e7 ${pct(a + w * 0.46)}, ` +
          `#e4d8c4 ${pct(a + w * 0.66)}, ` +
          `#c8b99f ${pct(a + w * 0.84)}, ` +
          `#ad9b80 ${pct(c - w * 0.015)}, ` +
          `rgba(255,253,247,0) ${pct(c)})`;
        host.style.setProperty("--peel-bg", bg);
      } else {
        host.style.setProperty("--peel-bg", "linear-gradient(transparent, transparent)");
      }
      host.style.setProperty("--peel-shadow-a", (0.55 * envelope).toFixed(3));
    }

    function endPeel() {
      if (peelRaf) {
        window.cancelAnimationFrame(peelRaf);
        peelRaf = 0;
      }
      peelActive = false;
      host.classList.remove("is-peeling");
      host.style.removeProperty("--peel");
      host.style.removeProperty("--peel-bg");
      host.style.removeProperty("--peel-shadow-a");
    }

    function startPeel() {
      endPeel();
      if (REDUCED.matches) return;
      peelActive = true;
      host.classList.add("is-peeling");
      setPeelProgress(0);
      const start = performance.now();
      const step = (now) => {
        if (!peelActive) return;
        const raw = Math.min(1, (now - start) / PEEL_MS);
        setPeelProgress(easeInOutCubic(raw));
        if (raw < 1) {
          peelRaf = window.requestAnimationFrame(step);
        } else {
          peelRaf = 0;
          endPeel();
        }
      };
      peelRaf = window.requestAnimationFrame(step);
    }

    function resetToSad() {
      cancelReset();
      if (state !== "happy") return;

      petZone.classList.remove("is-hovering");
      clearPatDecay();
      pat.active = false;
      pat.pointerId = null;
      pat.dir = 0;
      pat.strokes = [];
      pat.progress = 0;
      pet.rockTarget = 0;
      pet.liftTarget = 0;
      keyboardMode = false;

      setMood("sad");
      setState("sad");
      updateTiltTarget();
      startPeel();
      statusEl.textContent = "She’s sad again. Pat her head to cheer her up.";
    }

    /* ----------------------------------------------------------------------
       Petting detection
       ---------------------------------------------------------------------- */

    function clearPatMeter() {
      patCount.textContent = "0";
      patFill.style.width = "0%";
      patMeter.classList.remove("is-visible", "is-bump");
    }

    function renderPatMeter(count) {
      patCount.textContent = String(count);
      patFill.style.width = `${(count / PAT_STROKES_NEEDED) * 100}%`;
      if (count > 0) {
        patMeter.classList.add("is-visible");
        patMeter.classList.remove("is-bump");
        void patMeter.offsetWidth;
        patMeter.classList.add("is-bump");
      } else {
        patMeter.classList.remove("is-visible", "is-bump");
      }
    }

    function setProgress(count) {
      pat.progress = count;
      petZone.dataset.progress = String(count);
      renderPatMeter(count);
      refreshGlow();
    }

    function clearPatDecay() {
      if (patDecayTimer !== null) {
        window.clearTimeout(patDecayTimer);
        patDecayTimer = null;
      }
    }

    // Use the pet zone's untransformed layout box, generously padded, so 3D
    // tilt and the pat wobble can't move the hit area out from under the cursor.
    function headBox() {
      const rect = host.getBoundingClientRect();
      const w = petZone.offsetWidth || layout.w * 0.54;
      const h = petZone.offsetHeight || layout.h * 0.29;
      const left = petZone.offsetLeft || layout.w * 0.225;
      const top = petZone.offsetTop || layout.h * 0.052;
      const padX = w * 0.16;
      const padY = h * 0.24;
      return {
        x0: rect.left + left - padX,
        x1: rect.left + left + w + padX,
        y0: rect.top + top - padY,
        y1: rect.top + top + h + padY,
      };
    }

    function inHead(x, y) {
      const box = headBox();
      return x >= box.x0 && x <= box.x1 && y >= box.y0 && y <= box.y1;
    }

    function schedulePatDecay() {
      clearPatDecay();
      patDecayTimer = window.setTimeout(() => {
        patDecayTimer = null;
        pat.strokes = [];
        pat.dir = 0;
        pet.rockTarget = 0;
        pet.liftTarget = 0;
        if (pat.progress > 0) setProgress(0);
        if (state === "petting") setState("sad");
        refreshGlow();
      }, PAT_PAUSE_MS);
    }

    function deactivateHead() {
      petZone.classList.remove("is-hovering");
      pat.active = false;
      pat.pointerId = null;
      pat.dir = 0;
      if ((state === "sad" || state === "petting") && pat.progress > 0) {
        schedulePatDecay();
      }
      refreshGlow();
    }

    function trackHeadPat(event) {
      if (state !== "sad" && state !== "petting") return;
      const x = event.clientX;
      const y = event.clientY;
      const inside = inHead(x, y) && (event.pointerType !== "touch" || pointer.touching);

      if (!inside) {
        if (pat.active || petZone.classList.contains("is-hovering")) deactivateHead();
        return;
      }

      if (!pat.active) {
        clearPatDecay();
        pat.active = true;
        pat.pointerId = event.pointerId;
        pat.dir = 0;
        pat.entryX = x;
        pat.refX = x;
        pat.lastX = x;
        if (!pat.strokes.length) pat.lastStrokeT = performance.now();
      }
      if (!petZone.classList.contains("is-hovering")) {
        petZone.classList.add("is-hovering");
        refreshGlow();
      }
      onPetMove(event);
    }

    function onPetMove(event) {
      if (!pat.active || event.pointerId !== pat.pointerId) return;
      if (state !== "sad" && state !== "petting") return;

      const now = performance.now();
      const x = event.clientX;
      const span = Math.max(7, petZone.offsetWidth * PAT_STROKE_RATIO);

      if (pat.strokes.length && now - pat.lastStrokeT > PAT_PAUSE_MS) {
        pat.strokes = [];
        pat.dir = 0;
        pat.entryX = x;
        pat.refX = x;
        setProgress(0);
        if (state === "petting") setState("sad");
      }

      let counted = false;

      if (pat.dir === 0) {
        if (Math.abs(x - pat.entryX) >= span) {
          pat.dir = Math.sign(x - pat.entryX) || 1;
          pat.refX = x;
        }
      } else {
        if ((x - pat.refX) * pat.dir > 0) pat.refX = x;

        if ((pat.refX - x) * pat.dir >= span) {
          pat.dir = -pat.dir;
          pat.refX = x;
          pat.lastStrokeT = now;
          pat.strokes.push(now);
          pat.strokes = pat.strokes.filter((t) => now - t <= PAT_WINDOW_MS);
          counted = true;
        }
      }

      if (counted) {
        const count = Math.min(PAT_STROKES_NEEDED, pat.strokes.length);
        setProgress(count);
        if (state === "sad") setState("petting");

        if (!REDUCED.matches) {
          pet.rockTarget = pat.dir * (1 + count * 0.14);
          pet.liftTarget = 0.5 + count * 0.18;
        }
        refreshGlow();

        clearPatDecay();
        if (count >= PAT_STROKES_NEEDED) {
          triggerSpin("wiggle");
          return;
        }
        schedulePatDecay();
      }

      pat.lastX = x;
    }

    /* ----------------------------------------------------------------------
       Spin + reveal
       ---------------------------------------------------------------------- */

    function triggerSpin(trigger = "wiggle") {
      if (state === "spinning" || state === "happy") return;

      keyboardMode = trigger === "keyboard";
      cancelReset();
      endPeel();
      clearPatDecay();
      window.clearTimeout(spinSwapTimer);
      window.clearTimeout(spinEndTimer);
      spinSwapTimer = null;
      spinEndTimer = null;

      petZone.classList.remove("is-hovering");
      pat.active = false;
      pat.pointerId = null;
      pat.dir = 0;
      pat.strokes = [];
      pat.progress = 0;
      petZone.dataset.progress = "0";
      clearPatMeter();
      pet.rockTarget = 0;
      pet.liftTarget = 0;

      view.tx = 0;
      view.ty = 0;

      setState("spinning");

      const token = ++spinToken;

      if (REDUCED.matches) {
        setMood("happy");
        finishSpin();
        return;
      }

      host.classList.add("is-spinning");

      spinSwapTimer = window.setTimeout(() => {
        spinSwapTimer = null;
        if (token === spinToken && state === "spinning") setMood("happy");
      }, SPIN_MS * 0.5);

      spinEndTimer = window.setTimeout(() => {
        spinEndTimer = null;
        if (token === spinToken) finishSpin();
      }, SPIN_MS + 140);
    }

    function finishSpin() {
      if (state !== "spinning") return;

      window.clearTimeout(spinSwapTimer);
      window.clearTimeout(spinEndTimer);
      spinSwapTimer = null;
      spinEndTimer = null;

      if (mood !== "happy") setMood("happy");

      host.classList.remove("is-spinning");
      setState("happy");
      updateTiltTarget();

      statusEl.textContent =
        "She’s happy! Keep your cursor on the sticker to stay a while, or move off to reset her.";

      const mouseOverCard =
        pointer.type !== "touch" && pointer.inside && pointOverCard(pointer.x, pointer.y);

      if (keyboardMode) {
        scheduleReset(KEYBOARD_HAPPY_MS);
      } else if (pointer.type === "touch") {
        scheduleReset(TOUCH_HAPPY_MS);
      } else if (mouseOverCard) {
        cancelReset();
      } else {
        scheduleReset(RESET_LEAVE_MS);
      }
    }

    /* ----------------------------------------------------------------------
       Global pointer + focus events
       ---------------------------------------------------------------------- */

    on(
      window,
      "pointermove",
      (event) => {
        if (event.pointerType === "touch") {
          if (pointer.touching) {
            pointer.x = event.clientX;
            pointer.y = event.clientY;
            computeLayout();
            pointer.overCard = pointOverCard(pointer.x, pointer.y);
            pointer.inside = pointer.overCard;
            updateTiltTarget();
            trackHeadPat(event);
            if (state === "happy" && pointer.overCard) cancelReset();
          }
          return;
        }

        pointer.type = event.pointerType || "mouse";
        pointer.x = event.clientX;
        pointer.y = event.clientY;
        computeLayout();
        pointer.overCard = pointOverCard(pointer.x, pointer.y);
        pointer.inside = pointer.overCard;

        updateTiltTarget();
        trackHeadPat(event);

        if (state === "happy") {
          if (pointer.overCard) cancelReset();
          else scheduleReset(RESET_LEAVE_MS);
        }
      },
      { passive: true }
    );

    on(
      window,
      "pointerdown",
      (event) => {
        if (event.pointerType === "touch") {
          cancelReset();
          pointer.type = "touch";
          pointer.touching = true;
          pointer.x = event.clientX;
          pointer.y = event.clientY;
          computeLayout();
          pointer.overCard = pointOverCard(pointer.x, pointer.y);
          pointer.inside = pointer.overCard;
          updateTiltTarget();
          trackHeadPat(event);
          if (state === "happy" && !pointer.overCard) scheduleReset(160);
          return;
        }

        pointer.x = event.clientX;
        pointer.y = event.clientY;
        computeLayout();
        pointer.overCard = pointOverCard(pointer.x, pointer.y);
        pointer.inside = pointer.overCard;
        updateTiltTarget();
        trackHeadPat(event);

        if (state === "happy" && !pointer.overCard) scheduleReset(140);
      },
      { passive: true }
    );

    function onTouchRelease(event) {
      if (event.pointerType !== "touch") return;
      pointer.touching = false;
      pointer.inside = false;
      pointer.overCard = false;
      updateTiltTarget();
      if (state === "sad" || state === "petting") deactivateHead();
      if (state === "happy") scheduleReset(TOUCH_HAPPY_MS);
    }

    on(window, "pointerup", onTouchRelease, { passive: true });
    on(window, "pointercancel", onTouchRelease, { passive: true });

    on(document.documentElement, "pointerleave", (event) => {
      if (event.pointerType === "touch") return;

      pointer.inside = false;
      pointer.overCard = false;
      updateTiltTarget();
      petZone.classList.remove("is-hovering");

      if (state === "sad" || state === "petting") deactivateHead();
      if (state === "happy") scheduleReset(RESET_LEAVE_MS);
    });

    on(window, "blur", () => {
      pointer.inside = false;
      pointer.touching = false;
      pointer.overCard = false;
      updateTiltTarget();
      petZone.classList.remove("is-hovering");

      if (state === "sad" || state === "petting") deactivateHead();
      if (state === "happy") scheduleReset(RESET_LEAVE_MS);
    });

    /* ----------------------------------------------------------------------
       Pet zone events
       ---------------------------------------------------------------------- */

    on(petZone, "click", (event) => {
      if (state !== "sad" && state !== "petting") return;
      const viaKeyboard = event.detail === 0;
      triggerSpin(viaKeyboard ? "keyboard" : event.pointerType === "touch" ? "tap" : "click");
    });

    on(petZone, "blur", () => {
      if (state === "happy" && keyboardMode) scheduleReset(180);
    });

    on(spinner, "animationend", (event) => {
      if (event.animationName === "card-spin" && state === "spinning") finishSpin();
    });

    /* ----------------------------------------------------------------------
       Media query changes
       ---------------------------------------------------------------------- */

    function onMediaChange() {
      if (REDUCED.matches) {
        pet.rockTarget = 0;
        pet.liftTarget = 0;
      }
      updateTiltTarget();
    }

    [FINE, COARSE, REDUCED].forEach((query) => {
      if (typeof query.addEventListener === "function") {
        on(query, "change", onMediaChange);
      } else if (typeof query.addListener === "function") {
        query.addListener(onMediaChange);
        cleanups.push(() => query.removeListener(onMediaChange));
      }
    });

    /* ----------------------------------------------------------------------
       Init
       ---------------------------------------------------------------------- */

    const sadSrc =
      host.getAttribute("sad-src") || new URL("assets/sad-sticker.png", SCRIPT_BASE).href;
    const happySrc =
      host.getAttribute("happy-src") || new URL("assets/happy-sticker.png", SCRIPT_BASE).href;
    if (sadImg.getAttribute("src") !== sadSrc) sadImg.src = sadSrc;
    if (happyImg.getAttribute("src") !== happySrc) happyImg.src = happySrc;

    host.dataset.mood = "sad";
    host.dataset.state = "sad";
    host.classList.remove("is-spinning");
    endPeel();
    mood = "sad";
    state = "sad";

    pointer.type = FINE.matches ? "mouse" : "touch";
    computeLayout();

    let observer = null;
    if ("ResizeObserver" in window) {
      observer = new ResizeObserver(computeLayout);
      observer.observe(host);
    }
    on(window, "resize", computeLayout);

    syncMoodUi("sad");
    refreshGlow();
    updateTiltTarget();

    lastFrame = performance.now();
    rafId = window.requestAnimationFrame((now) => {
      if (destroyed) return;
      lastFrame = now;
      rafId = window.requestAnimationFrame(frame);
    });

    return function cleanup() {
      destroyed = true;
      window.cancelAnimationFrame(rafId);
      cancelReset();
      endPeel();
      clearPatDecay();
      window.clearTimeout(spinSwapTimer);
      window.clearTimeout(spinEndTimer);
      if (observer) observer.disconnect();
      cleanups.forEach((fn) => fn());
    };
  }

  class DoggieSticker extends HTMLElement {
    constructor() {
      super();
      const root = this.attachShadow({ mode: "open" });
      const style = document.createElement("style");
      style.textContent = CSS;
      root.appendChild(style);
      const holder = document.createElement("div");
      holder.innerHTML = TEMPLATE;
      while (holder.firstChild) root.appendChild(holder.firstChild);
    }

    connectedCallback() {
      if (this._cleanup) return;
      this._cleanup = initSticker(this);
    }

    disconnectedCallback() {
      if (!this._cleanup) return;
      this._cleanup();
      this._cleanup = null;
    }
  }

  if (!customElements.get("doggie-sticker")) {
    customElements.define("doggie-sticker", DoggieSticker);
  }
})();
