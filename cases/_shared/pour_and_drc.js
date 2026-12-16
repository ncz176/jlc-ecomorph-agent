// Parameterized JLCEDA Pro client netlist sync + GND stitching vias + dual-layer pour + client PCB DRC check.
// Expects optional __args: { width, height, margin, vias: [[x, y], ...] }
const width = Number(__args.width || 1600);
const height = Number(__args.height || 1000);
const margin = Number(__args.margin || 30);
const vias = Array.isArray(__args.vias) && __args.vias.length
  ? __args.vias
  : [
      [margin + 260, margin + 110],
      [width - margin - 240, margin + 110],
      [margin + 260, height - margin - 110],
      [width - margin - 240, height - margin - 110],
    ];

const out = {
  board: { width, height, margin },
  importOk: null,
  stitchingVias: [],
  pours: [],
  saved: false,
  clientDrcPassed: null,
  clientDrcCategories: -1,
  clientDrcDetails: [],
};

// 1. Ensure schematic sheet(s) & PCB are open and sync schematic -> PCB netlist (preserves placement & routed tracks)
const schPages = await pagesOf();
for (const pg of schPages) {
  const t = await eda.dmt_EditorControl.openDocument(pg.uuid);
  if (t) await eda.dmt_EditorControl.waitForDocumentReady(t);
}
const pcbList = typeof pcbs !== 'undefined' ? pcbs : await pcbsOf();
if (!pcbList.length) throw new Error('no PCB in this project');
const pcbTab = await eda.dmt_EditorControl.openDocument(pcbList[0].uuid);
if (pcbTab) {
  await eda.dmt_EditorControl.waitForDocumentReady(pcbTab);
  await eda.dmt_EditorControl.activateDocument(pcbTab);
}
await new Promise((r) => setTimeout(r, 1000));

out.importOk = await eda.pcb_Document.importChanges(undefined, true);
await new Promise((r) => setTimeout(r, 1000));

// 2. Place GND stitching vias in open corners so L1 & L2 pours bond without island stripping
for (const [vx, vy] of vias) {
  const v = await eda.pcb_PrimitiveVia.create('GND', Number(vx), Number(vy), 12, 24);
  out.stitchingVias.push({ x: vx, y: vy, id: v && v.getState_PrimitiveId ? v.getState_PrimitiveId() : null });
}
await new Promise((r) => setTimeout(r, 500));

// 3. Create 2-layer GND pours using Y-up top-left ['R', margin, height - margin, width - 2*margin, height - 2*margin, 0, 0]
const rw = width - 2 * margin;
const rh = height - 2 * margin;
for (const layer of [1, 2]) {
  const poly = eda.pcb_MathPolygon.createPolygon(['R', margin, height - margin, rw, rh, 0, 0]);
  const p = await eda.pcb_PrimitivePour.create('GND', layer, poly, 'solid', false, `GND_L${layer}`, 5, 10, false);
  const id = p && p.getState_PrimitiveId ? p.getState_PrimitiveId() : null;
  const rec = { layer, id, filled: false };
  try {
    await new Promise((r) => setTimeout(r, 700));
    const border = id ? await eda.pcb_PrimitivePour.get(id) : p;
    const poured = border && border.rebuildCopperRegion ? await border.rebuildCopperRegion() : null;
    rec.filled = !!poured;
    if (poured && poured.getState_PrimitiveId) rec.pouredId = poured.getState_PrimitiveId();
  } catch (e) {
    rec.fillErr = String((e && e.message) || e);
  }
  out.pours.push(rec);
}

await new Promise((r) => setTimeout(r, 800));
await eda.pcb_Document.save();
out.saved = true;

// 4. Authoritative JLCEDA Pro client PCB DRC check
const details = await eda.pcb_Drc.check(true, false, true);
const passed = await eda.pcb_Drc.check(true, false, false);
out.clientDrcDetails = Array.isArray(details) ? details : [];
out.clientDrcCategories = out.clientDrcDetails.length;
out.clientDrcPassed = Boolean(passed) && out.clientDrcCategories === 0;
return out;
