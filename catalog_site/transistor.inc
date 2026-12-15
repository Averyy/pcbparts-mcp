    <figure class="po-art">
      <div class="po-orient" role="group" aria-label="Select the side facing you">
        <button type="button" aria-pressed="true" data-side="front">
          <svg viewBox="0 0 22 22" aria-hidden="true">
            <path d="M3 16V11a8 8 0 1 1 16 0v5Z" />
            <path d="M3 16h16" stroke-width="3" />
            <path d="M5 11h.1m5.9 0h.1m5.9 0h.1" stroke-width="2.8" /></svg
          >Flat face
        </button>
        <button type="button" aria-pressed="false" data-side="back">
          <svg viewBox="0 0 22 22" aria-hidden="true">
            <path d="M3 6v5a8 8 0 1 0 16 0V6Z" />
            <path d="M3 6h16" stroke-width="3" />
            <path d="M5 11h.1m5.9 0h.1m5.9 0h.1" stroke-width="2.8" /></svg
          >Rounded back
        </button>
      </div>
      <div class="po-drawing">
        <svg class="po-diagram" viewBox="0 0 640 422" role="img" aria-labelledby="po-title po-desc">
          <title id="po-title">{{drawing_title}}</title>
          <desc id="po-desc">
            Flat face, leads down. Pin 1 emitter on the left, pin 2 base in the middle, pin 3 collector on the right.
          </desc>
          <defs>
            <linearGradient id="resin" x1=".1" y1="0" x2=".8" y2="1">
              <stop stop-color="#4e5656" />
              <stop offset=".19" stop-color="#343b3d" />
              <stop offset=".57" stop-color="#252b2d" />
              <stop offset="1" stop-color="#131819" />
            </linearGradient>
            <linearGradient id="barrel">
              <stop stop-color="#0d1111" />
              <stop offset=".045" stop-color="#444c4e" />
              <stop offset=".1" stop-color="#646c6c" />
              <stop offset=".16" stop-color="#4e5758" />
              <stop offset=".32" stop-color="#383e3e" />
              <stop offset=".57" stop-color="#222729" />
              <stop offset=".84" stop-color="#101416" />
              <stop offset=".96" stop-color="#232729" />
              <stop offset="1" stop-color="#444b49" />
            </linearGradient>
            <linearGradient id="rim">
              <stop stop-color="#0a1010" />
              <stop offset=".02" stop-color="#677371" />
              <stop offset=".04" stop-color="#3f4948" />
              <stop offset=".12" stop-color="#313737" />
              <stop offset=".88" stop-color="#151919" />
              <stop offset=".95" stop-color="#090c0c" />
              <stop offset="1" stop-color="#485550" />
            </linearGradient>
            <linearGradient id="top" x2=".9" y2=".2">
              <stop stop-color="#adb9b6" />
              <stop offset=".14" stop-color="#7d8887" />
              <stop offset=".55" stop-color="#515957" />
              <stop offset=".86" stop-color="#373f3a" />
              <stop offset="1" stop-color="#737f79" />
            </linearGradient>
            <linearGradient id="tin">
              <stop stop-color="#7c888c" />
              <stop offset=".09" stop-color="#eff7f5" />
              <stop offset=".19" stop-color="#fdfcf5" />
              <stop offset=".23" stop-color="#d7dad6" />
              <stop offset=".29" stop-color="#ababaa" />
              <stop offset=".55" stop-color="#a2aaaa" />
              <stop offset=".72" stop-color="#82898c" />
              <stop offset=".84" stop-color="#d8ddd7" />
              <stop offset=".9" stop-color="#676e73" />
              <stop offset="1" stop-color="#4b5255" />
            </linearGradient>
            <linearGradient id="tip" x2="0" y2="1">
              <stop stop-color="#03070b" stop-opacity=".95" />
              <stop offset=".21" stop-color="#0f1b1d" stop-opacity=".45" />
              <stop offset=".4" stop-color="#fffbef" stop-opacity=".25" />
              <stop offset=".75" stop-color="#779199" stop-opacity=".06" />
              <stop offset=".98" stop-color="#132121" stop-opacity=".33" />
              <stop offset="1" stop-color="#060807" stop-opacity=".62" />
            </linearGradient>
            <linearGradient id="ink" x2=".6" y2="1">
              <stop stop-color="#dadcd2" />
              <stop offset="1" stop-color="#babeaf" />
            </linearGradient>
            <filter id="grain" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB">
              <feTurbulence type="fractalNoise" baseFrequency=".76" numOctaves="3" stitchTiles="stitch" />
              <feColorMatrix type="saturate" values="0" />
            </filter>
            <filter id="moldshadow" x="-40%" y="-20%" width="180%" height="170%">
              <feDropShadow dx="0" dy="9" stdDeviation="9" flood-color="#010808" flood-opacity=".52" />
            </filter>
            <path id="lead-outline" d="M-14 229H14V258L10 265V344L8.5 347H-8.5L-10 344V265L-14 258Z" />
            <g id="lead">
              <use href="#lead-outline" fill="url(#tin)" />
              <use href="#lead-outline" fill="url(#tip)" />
              <path d="M-8 268V343M5.5 266V344" fill="none" stroke="#fff" stroke-opacity=".26" />
              <path d="M-8 345H8" stroke="#c8d3d1" stroke-width="1.3" />
            </g>
            <path
              id="outline"
              d="M218 27Q320 18 422 27Q432 28 433 39L435 124L432 233Q432 241 424 242H216Q208 241 208 233L205 124L207 39Q208 28 218 27Z"
            />
            <clipPath id="texture-area"><use href="#outline" /></clipPath>
          </defs>
          <g fill="none" stroke="var(--muted)" opacity=".28" stroke-width=".9">
            <path d="M320 0V20M86 134H205M435 134H554M117 241H523" stroke-dasharray="4 5" />
            <path d="M125 30v206M118 26h71M118 241h71M120 32l10-11m-10 225 10-11" />
            <path d="M185 10h-14v14M455 10h14v14M185 258h-14v-14M455 258h14v-14" />
          </g>
          <g fill="var(--muted)" font-family="JB,monospace" font-size="13" letter-spacing="1">
            <text transform="translate(110 133) rotate(-90)" text-anchor="middle">{{case}}</text>
            <text x="541" y="68" text-anchor="middle">NPN</text>
          </g>
          <g stroke-linecap="round" stroke-width="2.6" fill="none" stroke="var(--soft)" transform="translate(540 134)">
            <circle r="39" stroke-width="1.5" stroke-opacity=".45" />
            <path d="M-13-23V23" stroke-width="5" />
            <path d="M-13-11L15-29V-50" stroke="var(--c)" />
            <path d="M-13 11L15 29V50" stroke="var(--e)" />
            <path d="M15 29L1 27L7 17Z" stroke="none" fill="var(--e)" />
            <path d="M-47 0H-16" stroke="var(--b)" />
          </g>
          <g fill="none" stroke-width="1.8" stroke-linejoin="round" class="po-traces">
            <path class="po-left" d="M260 303H210L154 359H107V414" />
            <path class="po-mid" d="M320 330V414" />
            <path class="po-right" d="M380 303H430L486 359H533V414" />
          </g>
          <g class="po-mold" filter="url(#moldshadow)">
            <use href="#lead" x="260" />
            <use href="#lead" x="320" />
            <use href="#lead" x="380" />
            <use href="#outline" fill="url(#rim)" stroke="#090f0d" stroke-width="2" />
            <g class="po-face">
              <path d="M218 27Q320 18 422 27L413 35H227Z" fill="url(#top)" />
              <path d="M227 34H413L417 130L414 236Q414 240 409 240H231Q226 240 226 236L223 130Z" fill="url(#resin)" />
              <path d="M222 236L220 133L224 38" fill="none" stroke="#75807e" stroke-opacity=".51" stroke-width="2" />
              <path d="M227 34H412" stroke="#a2aaa6" stroke-width="1.6" opacity=".78" />
              <path d="M412 35L417 130L414 237" fill="none" stroke="#080c0d" stroke-width="2" />
              <g
                fill="url(#ink)"
                text-anchor="middle"
                font-family="JB,monospace"
                font-weight="600"
                letter-spacing="2"
                font-size="{{mark_size}}"
              >
                <text x="320" y="124">2N</text>
                <text x="320" y="184">{{marking}}</text>
              </g>
            </g>
            <g class="po-back">
              <use href="#outline" fill="url(#barrel)" />
              <ellipse
                cx="320"
                cy="134"
                rx="45"
                ry="45"
                stroke="#0b1212"
                stroke-opacity=".42"
                stroke-width="3"
                fill="#000"
                opacity=".16"
              />
              <path d="M275 134A45 45 0 0 0 365 134" fill="none" stroke="#d9eae8" stroke-opacity=".17" />
            </g>
            <g clip-path="url(#texture-area)">
              <rect
                x="200"
                y="18"
                width="240"
                height="227"
                opacity=".38"
                filter="url(#grain)"
                style="mix-blend-mode: overlay"
              />
              <rect x="200" y="18" width="240" height="227" opacity=".105" filter="url(#grain)" />
            </g>
            <path d="M214 30Q320 19 426 30" fill="none" stroke="#bdccc8" opacity=".47" stroke-width="1.3" />
            <path d="M211 238Q318 241 429 238" fill="none" stroke="#0f1112" stroke-width="2" />
          </g>
          <g class="po-joints" stroke="var(--paper)" stroke-width="2">
            <circle cx="260" cy="303" r="6" class="po-left" />
            <circle cx="320" cy="330" r="6" class="po-mid" />
            <circle cx="380" cy="303" r="6" class="po-right" />
          </g>
        </svg>
        <div class="po-pads">
          <button type="button" data-pin="1" aria-controls="po-detail1" aria-expanded="false"><b>1</b>Emitter</button>
          <button type="button" data-pin="2" aria-controls="po-detail2" aria-expanded="false"><b>2</b>Base</button>
          <button type="button" data-pin="3" aria-controls="po-detail3" aria-expanded="false"><b>3</b>Collector</button>
        </div>
      </div>
    </figure>
