const out = {
  importOk: null,
  stitchingVias: [],
  pours: [],
  saved: false,
  clientDrcPassed: null,
  clientDrcCategories: -1,
  clientDrcDetails: [],
};

// 1. Ensure schematic sheet(s) & PCB are open and sync schematic -> PCB netlist safely (preserves placement & routed tracks)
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

// 2. Place 4 GND stitching vias in open board corners so Layer 1 & Layer 2 GND pours bond cleanly without island stripping
for (const [vx, vy] of [[320, 140], [1360, 140], [320, 860], [1360, 860]]) {
  const v = await eda.pcb_PrimitiveVia.create('GND', vx, vy, 12, 24);
  out.stitchingVias.push({ x: vx, y: vy, id: v && v.getState_PrimitiveId ? v.getState_PrimitiveId() : null });
}
await new Promise((r) => setTimeout(r, 500));

// 3. Create 2-layer GND pours in Y-up coordinates: board is 0..1600 x 0..1000; top-left (30, 970), w=1540, h=940 => x=30..1570, y=30..970
for (const layer of [1, 2]) {
  const poly = eda.pcb_MathPolygon.createPolygon(['R', 30, 970, 1540, 940, 0, 0]);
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
