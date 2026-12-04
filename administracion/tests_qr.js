// Pruebas locales sin navegador, red ni bases de datos.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const qrcode = require('./static/administracion/vendor/qrcode.js');
const jsQR = require('./static/administracion/vendor/jsQR.js');
const uuid = 'd2d79321-267c-4a91-84db-518daabbab88';
const codigo = qrcode(0, 'M');
codigo.addData(uuid, 'Byte');
codigo.make();
const escala = 6, margen = 4, modulos = codigo.getModuleCount();
const ancho = (modulos + margen * 2) * escala;
const pixeles = new Uint8ClampedArray(ancho * ancho * 4);
for (let y = 0; y < ancho; y++) for (let x = 0; x < ancho; x++) {
    const fila = Math.floor(y / escala) - margen, columna = Math.floor(x / escala) - margen;
    const oscuro = fila >= 0 && columna >= 0 && fila < modulos && columna < modulos && codigo.isDark(fila, columna);
    const posicion = (y * ancho + x) * 4;
    pixeles[posicion] = pixeles[posicion + 1] = pixeles[posicion + 2] = oscuro ? 0 : 255;
    pixeles[posicion + 3] = 255;
}
assert.strictEqual(jsQR(pixeles, ancho, ancho).data, uuid);

const elementos = {}, eventos = {};
function elemento(id) {
    if (!elementos[id]) elementos[id] = {value: '', readOnly: false, hidden: false, textContent: '', options: [],
        selectedOptions: [{textContent: 'Persona ficticia'}], classList: {toggle() {}},
        querySelector() { return null; }, replaceChildren() {}, addEventListener(nombre, fn) { this[nombre] = fn; }};
    return elementos[id];
}
elemento('datosTrabajadoresCosecha').textContent = JSON.stringify({
    'ficticio': {qr_uuid: uuid, tipo_unidad: 'CAPACHO', tarifa: 500, unidad: 'Capachos'},
    'otro': {qr_uuid: uuid, tipo_unidad: 'KG', tarifa: 300, unidad: 'Kilos'},
});
const entorno = {document: {getElementById: elemento, addEventListener(nombre, fn) { eventos[nombre] = fn; }}, window: {addEventListener() {}, matchMedia() { return {matches:false}; }}, Option: function (texto, valor) { this.value = valor; }};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'static/administracion/js/planillera.js'), 'utf8'), entorno);
eventos.DOMContentLoaded();
elemento('id_trabajador').value = 'ficticio'; elemento('id_trabajador').change();
assert.strictEqual(elemento('id_cantidad').value, '1');
assert.strictEqual(elemento('id_cantidad').readOnly, true);
elemento('id_trabajador').value = 'otro'; elemento('id_trabajador').change();
assert.strictEqual(elemento('id_cantidad').value, '');
assert.strictEqual(elemento('id_cantidad').readOnly, false);
elemento('id_trabajador').options = [{value: 'ficticio'}];
eventos['trabajador-identificado']({detail: {trabajador: 'ficticio', qr_uuid: uuid, tipo_unidad: 'CAPACHO', tarifa: 700, unidad: 'Capachos'}});
assert.strictEqual(elemento('id_trabajador_qr').value, uuid);
assert.strictEqual(elemento('id_cantidad').value, '1');
assert.strictEqual(elemento('tarifaEntrega').textContent, 'Capachos · $700 por unidad');
elemento('id_trabajador').change();
assert.strictEqual(elemento('id_trabajador_qr').value, '');
for (const nombre of ['lector_qr.js', 'imprimir_qr.js', 'planillera.js']) {
    new vm.Script(fs.readFileSync(path.join(__dirname, 'static/administracion/js', nombre), 'utf8'));
}
console.log('QR generado y decodificado: solo UUID; cantidad CAPACHO, selección manual, asignación actual y JavaScript correctos.');

// Consultas deliberadamente lentas: comprobar el orden de liberación, no solo el resultado.
function consultaPendiente() {
    let resolver, rechazar;
    const promesa = new Promise((resolve, reject) => { resolver = resolve; rechazar = reject; });
    return {promesa, resolver, rechazar};
}
const vaciarPromesas = async () => { for (let n=0;n<12;n++) await Promise.resolve(); };
function lectorSimulado(offline=false) {
    const nodos={}, documento={}, ventana={}, cuadros=new Map(), pistas=[], peticiones=[], identificados=[];
    let indice=0, qr=null;
    const nodo=id=>nodos[id]||(nodos[id]={value:'',hidden:false,disabled:false,textContent:'',eventos:{},
        addEventListener(tipo,fn){this.eventos[tipo]=fn;},dispatchEvent(){},
        click(){if(!this.disabled)return this.eventos.click();}});
    const video=nodo('videoQR');
    Object.assign(video,{srcObject:null,readyState:2,videoWidth:1,videoHeight:1,
        async play(){this.paused=false;},pause(){this.paused=true;}});
    const doc={hidden:false,getElementById:nodo,
        createElement(){return {getContext(){return {drawImage(){},getImageData(){return {data:new Uint8ClampedArray(4),width:1,height:1};}};}};},
        addEventListener(tipo,fn){documento[tipo]=fn;},
        dispatchEvent(evento){if(evento.type==='trabajador-identificado')identificados.push(evento.detail);documento[evento.type]?.(evento);}};
    nodo('lectorQR').dataset={url:'/planillera/identificar-qr/'};
    const consultar=()=>{
        assert.strictEqual(video.srcObject,null,'La consulta empezó antes de liberar el vídeo');
        assert.ok(pistas.length && pistas.every(p=>p.readyState==='ended'),'La cámara física seguía activa al consultar');
        assert.strictEqual(nodo('mensajeQR').textContent,'Identificando trabajador...');
        const pendiente=consultaPendiente();peticiones.push(pendiente);return pendiente.promesa;
    };
    const win={addEventListener(tipo,fn){ventana[tipo]=fn;}};
    if(offline)win.AgroJornada={usarCatalogo:()=>true,identificar:consultar};
    const ambiente={document:doc,window:win,Error,TypeError,Uint8ClampedArray,
        Event:function(type){this.type=type;},CustomEvent:function(type,opciones){this.type=type;this.detail=opciones.detail;},
        fetch:()=>{assert.ok(!offline,'El modo offline intentó consultar la red');return consultar();},
        navigator:{mediaDevices:{async getUserMedia(){const pista={readyState:'live',stop(){this.readyState='ended';}};pistas.push(pista);return {getTracks:()=>[pista]};}}},
        requestAnimationFrame(fn){cuadros.set(++indice,fn);return indice;},cancelAnimationFrame(id){cuadros.delete(id);},
        jsQR:()=>qr?{data:qr}:null};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,'static/administracion/js/lector_qr.js'),'utf8'),ambiente);
    documento.DOMContentLoaded();
    return {nodo,video,pistas,peticiones,identificados,doc,ventana,
        async abrir(){await nodo('iniciarQR').click();},
        leer(valor){qr=valor;const [id,fn]=cuadros.entries().next().value||[];if(fn){cuadros.delete(id);fn();}},
        aceptar(n,nombre='Persona ficticia'){
            const datos={nombre,trabajador:nombre,qr_uuid:uuid};
            peticiones[n].resolver(offline?datos:{redirected:false,ok:true,headers:{get:()=> 'application/json'},async json(){return datos;}});
        },
        evento(tipo){documento[tipo]?.();}};
}

async function probarLiberacionInmediata() {
    let pruebas=0;
    for(const offline of [false,true]) {
        const lector=lectorSimulado(offline);await lector.abrir();lector.leer(uuid);
        assert.strictEqual(lector.peticiones.length,1);
        assert.strictEqual(lector.video.srcObject,null);
        assert.strictEqual(lector.identificados.length,0,'La identificación todavía no debía haber terminado');
        for(let n=0;n<5;n++)lector.leer(uuid);
        await lector.abrir();assert.strictEqual(lector.peticiones.length,1,'La consulta se duplicó mientras estaba ocupada');
        lector.aceptar(0);await vaciarPromesas();
        assert.strictEqual(lector.identificados.length,1);
        assert.ok(lector.nodo('iniciarQR').disabled && !lector.nodo('cancelarLecturaQR').hidden);
        lector.evento('cosecha-lista-siguiente');await vaciarPromesas();
        assert.ok(lector.video.srcObject,'La confirmación no reactivó la cámara');
        assert.strictEqual(lector.peticiones.length,1,'El mismo QR se volvió a consultar al reactivar');
        pruebas++;
    }
    for(const offline of [false,true]) {
        const lector=lectorSimulado(offline);await lector.abrir();lector.leer(uuid);
        if(offline)lector.peticiones[0].rechazar(new Error('QR no autorizado para esta jornada.'));
        else lector.peticiones[0].resolver({redirected:false,ok:false,headers:{get:()=> 'application/json'},async json(){return {error:'QR no autorizado para esta jornada.'};}});
        await vaciarPromesas();
        assert.ok(lector.nodo('mensajeQR').textContent.includes('no autorizado'));
        assert.strictEqual(lector.video.srcObject,null);
        assert.ok(!lector.nodo('iniciarQR').disabled && lector.identificados.length===0);
        await lector.abrir();assert.strictEqual(lector.peticiones.length,2,'No se pudo volver a intentar el mismo QR');
        lector.aceptar(1);await vaciarPromesas();assert.strictEqual(lector.identificados.length,1);
        pruebas++;
    }
    for(const rechazar of [false,true]) {
        const lector=lectorSimulado();await lector.abrir();lector.leer(uuid);
        await lector.nodo('cancelarLecturaQR').click();await vaciarPromesas();
        const otro='efcc3da3-cc21-428d-ae15-22b4f02f0f24';
        lector.leer(otro);assert.strictEqual(lector.peticiones.length,2);
        if(rechazar)lector.peticiones[0].rechazar(new Error('Respuesta antigua que debe ignorarse'));
        else lector.aceptar(0,'Persona cancelada');
        await vaciarPromesas();
        assert.strictEqual(lector.identificados.length,0);
        assert.strictEqual(lector.nodo('mensajeQR').textContent,'Identificando trabajador...');
        assert.ok(lector.nodo('iniciarQR').disabled);
        lector.aceptar(1,'Persona siguiente');await vaciarPromesas();
        assert.deepStrictEqual(lector.identificados.map(p=>p.nombre),['Persona siguiente']);
        pruebas++;
    }
    {
        const lector=lectorSimulado();await lector.abrir();lector.leer('no-es-un-uuid');
        assert.strictEqual(lector.peticiones.length,0);
        assert.ok(lector.video.srcObject && lector.pistas[0].readyState==='live','Un código inválido no debe iniciar una consulta');
        lector.leer(null);lector.leer(uuid);assert.strictEqual(lector.peticiones.length,1);
        lector.aceptar(0);await vaciarPromesas();pruebas++;
    }
    {
        const lector=lectorSimulado();await lector.abrir();lector.leer(uuid);
        lector.ventana.pagehide();lector.aceptar(0);await vaciarPromesas();
        assert.strictEqual(lector.video.srcObject,null);
        assert.ok(!lector.nodo('iniciarQR').disabled && lector.identificados.length===0);
        pruebas++;
    }
    {
        const lector=lectorSimulado();await lector.abrir();lector.leer(uuid);
        lector.doc.dispatchEvent({type:'trabajador-buscado',detail:{nombre:'Selección manual'}});
        lector.aceptar(0,'Respuesta antigua');await vaciarPromesas();
        assert.deepStrictEqual(lector.identificados.map(p=>p.nombre),['Selección manual']);
        assert.strictEqual(lector.video.srcObject,null);
        pruebas++;
    }
    console.log(pruebas+' pruebas del lector: cámara liberada antes de consultar online/offline, bloqueo de relecturas, confirmación, reintentos, cancelación y respuestas tardías correctos.');
}
probarLiberacionInmediata().catch(error=>{console.error(error);process.exitCode=1;});
