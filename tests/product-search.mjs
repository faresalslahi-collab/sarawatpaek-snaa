import assert from 'node:assert/strict'
import {matchesProduct} from '../frontend/src/lib/productSearch.ts'
const product = {item_name:'مَاء شملان', item_code:'AB-002', barcodes:['00045','09001']}
for(const query of ['','ماء','شملان ماء','ab-٠٠٢','۰۰۰۴۵','09001','ماء 002']) assert.ok(matchesProduct(product,query))
for(const query of ['غير موجود','AB-2','00046']) assert.ok(!matchesProduct(product,query))
assert.ok(matchesProduct({item_name:'برتقال'},'برتقال'))
import {scanProduct} from '../frontend/src/lib/productSearch.ts'
assert.equal(scanProduct([product],'٠٠٠٤٥'),product)
assert.equal(scanProduct([product],'ab-002'),product)
assert.equal(scanProduct([product],'0045'),undefined)
assert.equal(scanProduct([product,{item_code:'00045'}],'00045'),undefined)
