const assert=require('node:assert/strict')
const analyze=require('./analysis.js')
const sample=[
  {
    "batch": "North",
    "source": [
      120,
      512000
    ],
    "warehouse": [
      120,
      512000
    ]
  },
  {
    "batch": "South",
    "source": [
      89,
      235000
    ],
    "warehouse": [
      88,
      230500
    ]
  },
  {
    "batch": "West",
    "source": [
      90,
      120000
    ],
    "warehouse": [
      90,
      121000
    ]
  }
]
assert.ok(analyze(sample).flat().includes(-4500))
assert.throws(()=>analyze([]))
assert.throws(()=>analyze([{}]))
assert.throws(()=>analyze(Array(501).fill(sample[0])))
assert.throws(()=>analyze([sample[0],sample[0]]))
