<section class="supply" data-code="PART_CODE">
{{chart}}
<div class="volume">
<div class="section-title"><h2>Quantity pricing</h2><time id="tier-date">{{tiersDate}}</time></div>
<div id="breaks" aria-label="Select quantity break" role="group">{{breaks}}</div>
<div class="estimate"><label for="order-qty">Units</label><span>USD subtotal</span>
<input id="order-qty" min="1" max="9999999" value="1" type="number" inputmode="numeric"><output id="order-total" for="order-qty"></output>
</div>
<div class="part-notes" id="order-note"></div>
</div>
</section>
