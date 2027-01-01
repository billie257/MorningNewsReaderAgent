// Executed after native._READY inside a private, offline project copy only.
const pause = delay => new Promise(resolve => setTimeout(resolve, delay));
function read(raw) {
    const parsed = JSON.parse(raw);
    const nets = {};
    for (const part of Object.values(parsed.components)) {
        const ref = part.props.Designator;
        for (const [number, pin] of Object.entries(part.pinInfoMap)) {
            const key = ref + '.' + number;
            check(!Object.hasOwn(nets, key) && typeof pin.net === 'string', 'invalid contact ' + key);
            nets[key] = pin.net;
        }
    }
    return nets;
}
const desired = read(schNet);
const current = async () => read(await (await eda.pcb_ManufactureData.getNetlistFile('before', 'JLCEDA')).text());
const actual = await current();
const keys = Object.keys(desired);
const diff = keys.filter(k => desired[k] !== actual[k]);
check(!schDrc.length && keys.length === 231 && Object.keys(actual).length === keys.length,
      'unexpected page diagnostics or pin count ' + JSON.stringify(schDrc.slice(0,2)));
check(diff.length === 2 && diff.every(k => Object.hasOwn(target.delta,k) &&
      actual[k] === target.delta[k][0] && desired[k] === target.delta[k][1]),
      'wrong ECO ' + JSON.stringify(diff.map(k=>[k,actual[k],desired[k]]).slice(0,6)));
check(desired['J3.1'] === 'EPD_3V3' && desired['U1.22'] === 'EPD_EN', 'supply changed');
const api = eda.pcb_PrimitiveLine;
const branch = async () => (await api.getAll('EPD_3V3', 1)).filter(
    line => target.cut.includes(line.getState_PrimitiveId()));
const old = await branch();
check(old.length === target.cut.length && old.every(l => l.getState_LineWidth() === 16),
      'old supply branch not found');
check(await eda.pcb_Document.importChanges(drawings[0].uuid) === true, 'import failed');
let imported = false;
for(let attempt=0; attempt<15; attempt++) {
    await pause(500);
    const nets = await current();
    if (Object.keys(nets).length === keys.length && keys.every(k=>nets[k] === desired[k])) {
        imported = true;
        break;
    }
}
check(imported, 'PCB sync did not yield the expected endpoints');
check((await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid === target.pcb, 'board changed');
const before = await api.getAll();
const remove = before.filter(l=>target.cut.includes(l.getState_PrimitiveId()));
check(remove.length === 5, 'expected original tracks after net transfer');
check(await api.delete(remove) === true, 'could not remove old power branch');
for (let i=1; i<target.trace.length; i++) {
    const a=target.trace[i-1], b=target.trace[i];
    const segment=await api.create('EPD_PWR', 1, a[0],a[1],b[0],b[1],8,false);
    check(segment?.getState_PrimitiveId(), 'missing track');
}
const result = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
check(result.length === 1, 'unexpected copper pour count');
const regions = await eda.pcb_PrimitiveRegion.getAll();
check(regions.length === 1 && regions[0].getState_PrimitiveLock() &&
      regions[0].getState_Layer() === 12 &&
      [5,6,7,8].every(n=>regions[0].getState_RuleType().includes(n)), 'keepout changed');
const drc = await eda.pcb_Drc.checkDetailed({includeGroups:true});
const rat = await eda.pcb_Document.getRatlines();
check(await eda.pcb_Document.save() === true, 'save failed');
await pause(1000);
return {ok:true, imported, changes:diff.sort(), removed:remove.length,
        top:(await api.getAll('EPD_PWR',1)).length, pours:result.length, saved:true,
        drc:drc.state, errors:drc.totalCount, ratlines:rat.total, issues:drc.violations.slice(0,4)};
