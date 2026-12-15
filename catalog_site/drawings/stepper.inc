<div class="lab-control phase-control">
  <svg viewBox="0 0 82 82" width="68" height="68" aria-hidden="true">
    <circle cx="41" cy="41" r="36" fill="var(--pcb-inset)" stroke="var(--pcb-line)" stroke-width="2"/>
    <circle cx="41" cy="41" r="30" fill="none" stroke="var(--pcb-line)" stroke-dasharray="3 20.56" stroke-width="7" transform="rotate(-3 41 41)"/>
    <g id="phase-pointer"><path d="M41 40V12" stroke="var(--bright)" stroke-width="4" stroke-linecap="round"/><circle cx="41" cy="41" r="12" fill="url(#tin)"/><path d="M37 38h8v8h-8z" fill="#35464a"/></g>
  </svg>
  <div>Coil sequence<output id="phase" aria-live="polite">1 / 8 · A</output></div>
  <div><button id="step-once">Step</button><button id="step-cycle">Run cycle</button></div>
</div><p class="lab-hint">The dial tracks electrical phase. One cycle is eight half steps of the motor.</p>
