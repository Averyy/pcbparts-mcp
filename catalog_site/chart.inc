<div class="history">
<div class="section-title">
<h2>Stock &amp; price</h2>
<div class="plot-tools">
<div role="group" aria-label="Date range" id="ranges"><button data-range="7">7D</button><button data-range="14">14D</button><button data-range="31" aria-pressed="true">1M</button></div>
<button id="csv" title="Download displayed data as CSV" aria-label="Download displayed data as CSV"><svg viewBox="0 0 24 24"><path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/></svg></button></div>
</div>
<div class="metrics">
<div><i></i><b id="qty-day">$stock</b> in stock</div>
<div><i></i><b id="usd-day">$price</b> per unit</div>
<output id="asof"></output>
</div>
<div id="part-plot" role="slider" aria-label="Stock and price by date. Use left and right arrow keys to choose a day." tabindex="0" aria-valuemin="0"></div>
<div class="period" hidden>
  <span>Period</span><span>Low</span><span>High</span><span>Change</span>
  <span>Stock</span><span id="qty-low"></span><span id="qty-high"></span><span id="qty-diff"></span>
  <span>1 pc</span><span id="usd-low"></span><span id="usd-high"></span><span id="usd-diff"></span>
</div>
<div class="part-notes" id="plot-note"></div>
</div>
