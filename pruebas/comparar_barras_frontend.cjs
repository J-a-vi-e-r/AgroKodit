// Comparación exclusivamente local. No modifica estilos ni plantillas habituales.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {iniciar, esperar} = require('./navegador_cdp.cjs');
const raiz = path.resolve(__dirname, '..');
const salida = path.join(raiz, 'artefactos/propuestas_barra_frontend_design');
const css = fs.readFileSync(path.join(salida, 'propuestas.css'), 'utf8');
const habituales = [
    'administracion/templates/administracion/base.html',
    'administracion/templates/administracion/cuadrillas.html',
    'administracion/templates/administracion/formulario_cuadrilla.html',
    'administracion/templates/administracion/tarjeta_cuadrilla.html',
    'administracion/static/administracion/css/estilos.css',
    'administracion/static/administracion/css/tema.css',
    'administracion/static/administracion/css/gestion.css',
    'administracion/static/administracion/js/gestion_cuadrillas.js',
];
const hashes = () => Object.fromEntries(habituales.map(f => [f,
    crypto.createHash('sha256').update(fs.readFileSync(path.join(raiz, f))).digest('hex')]));
function contraste(a, b) {
    const l = c => c.match(/[\d.]+/g).slice(0, 3).map(Number).map(x => x / 255)
        .map(x => x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4)
        .reduce((s, x, i) => s + x * [.2126, .7152, .0722][i], 0);
    return (Math.max(l(a), l(b)) + .05) / (Math.min(l(a), l(b)) + .05);
}
function galeria() {
    const render = variante => `<article><header><span class="muestra ${variante}"></span><div><h2>Verde ${variante}</h2><p>${variante === 'bosque' ? 'Presencia firme, texto claro y contraste con el contenido.' : 'Verde medio, texto oscuro y una separación más suave.'}</p></div></header><a class="captura" id="enlace-${variante}" href="${variante}-light-expandida.png" target="_blank" rel="noopener"><img id="imagen-${variante}" src="${variante}-light-expandida.png" alt="Panel de Cuadrillas con barra ${variante}, tema claro y barra expandida"></a><p class="pie">Pulsa la captura para verla a tamaño completo.</p></article>`;
    return `<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Bosque o salvia · AgroKODIT</title><style>
    :root{color-scheme:light;--fondo:#f3f6f4;--superficie:#fff;--texto:#20352a;--secundario:#53685b;--borde:#d5e3da;--acento:#146c43}
    [data-tema="dark"]{color-scheme:dark;--fondo:#111b16;--superficie:#1c2b23;--texto:#edf5ef;--secundario:#b8cabc;--borde:#3b5143;--acento:#8cdbab}
    *{box-sizing:border-box}body{margin:0;font:16px/1.5 system-ui;background:var(--fondo);color:var(--texto)}main{max-width:1800px;margin:auto;padding:28px clamp(16px,3vw,52px)}h1{font-size:clamp(1.8rem,3vw,2.6rem);line-height:1.15;margin:0 0 12px;color:var(--acento)}h2{font-size:1.2rem;margin:0 0 4px}p{margin:0;max-width:75ch;color:var(--secundario)}.controles{display:flex;flex-wrap:wrap;align-items:end;gap:14px;margin:24px 0}label{display:grid;gap:5px;font-weight:600;font-size:.9rem}select{min-height:44px;padding:8px 36px 8px 12px;border:1px solid var(--borde);border-radius:8px;background:var(--superficie);color:var(--texto);font:inherit}a{color:var(--acento)}:focus-visible{outline:3px solid var(--acento);outline-offset:4px}.comparacion{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:24px}article{min-width:0;background:var(--superficie);border:1px solid var(--borde);border-radius:16px;overflow:hidden}article header{display:flex;gap:14px;align-items:center;padding:20px}article header p{font-size:.9rem}.muestra{width:44px;height:56px;border-radius:8px;flex-shrink:0}.muestra.bosque{background:#1d4d38}.muestra.salvia{background:#a5b99c}.captura{display:block;border-block:1px solid var(--borde)}img{display:block;width:100%;height:auto}.pie{padding:12px 20px;font-size:.85rem}.nota{margin-top:24px;padding:18px 0;border-top:1px solid var(--borde);font-size:.9rem}.nota p+p{margin-top:8px}#estado{font-size:.9rem;padding-bottom:10px}@media(max-width:850px){.comparacion{grid-template-columns:1fr}}@media(prefers-reduced-motion:no-preference){select{transition:border-color .15s ease}}
    </style><main><h1>Bosque o salvia</h1><p>Dos barras laterales para el mismo panel de Cuadrillas. Elige el tema y compara cómo se lee la navegación al abrirla o contraerla.</p><div class="controles"><label>Tema<select id="tema"><option value="light">Claro</option><option value="dark">Oscuro</option></select></label><label>Barra lateral<select id="estadoBarra"><option value="expandida">Expandida</option><option value="contraida">Contraída</option><option value="foco">Foco de teclado</option></select></label><span id="estado" role="status" aria-live="polite">Tema claro · Barra expandida</span></div><div class="comparacion">${render('bosque')}${render('salvia')}</div><div class="nota"><p>Capturas de las plantillas reales de Django, con datos ficticios en SQLite en memoria. Ambas propuestas conservan iconos, etiquetas, selección y foco. La adaptación oscura de salvia utiliza texto claro para asegurar el contraste.</p><p>El diseño habitual permanece intacto. Sin acceso a Atlas, migraciones, paquetes o instaladores. <a href="LEEME.md">Revisión de la skill, paletas y reproducción</a> · <a href="resultados.json">Resultados de las comprobaciones</a></p></div></main><script>
    const tema=document.getElementById('tema'), estado=document.getElementById('estadoBarra');
    function actualizar(){document.documentElement.dataset.tema=tema.value;for(const variante of ['bosque','salvia']){const archivo=variante+'-'+tema.value+'-'+estado.value+'.png';document.getElementById('imagen-'+variante).src=archivo;document.getElementById('imagen-'+variante).alt='Panel con barra '+variante+', '+tema.options[tema.selectedIndex].text+' y '+estado.options[estado.selectedIndex].text;document.getElementById('enlace-'+variante).href=archivo}document.getElementById('estado').textContent='Tema '+tema.options[tema.selectedIndex].text.toLowerCase()+' · Barra '+estado.options[estado.selectedIndex].text.toLowerCase()}
    tema.addEventListener('change',actualizar);estado.addEventListener('change',actualizar);
    </script></html>`;
}

(async () => {
    const original = hashes(), resultados = [];
    const navegador = await iniciar(), {cdp} = navegador;
    try {
        await cdp.enviar('Emulation.setDeviceMetricsOverride', {width:1440,height:1000,deviceScaleFactor:1,mobile:false});
        await cdp.enviar('Emulation.setEmulatedMedia', {features:[{name:'prefers-reduced-motion',value:'reduce'}]});
        await cdp.navegar('http://127.0.0.1:8012/accounts/login/');
        await cdp.evaluar("document.querySelector('[name=username]').value='88888888-8';document.querySelector('[name=password]').value='AgroKODIT-demo-2026!';document.getElementById('formLogin').requestSubmit()");
        await cdp.hasta("document.body.dataset.cuentaActiva==='si'");
        await cdp.navegar('http://127.0.0.1:8012/cuadrillas/');
        await cdp.evaluar(`(()=>{const estilo=document.createElement('style');estilo.textContent=${JSON.stringify(css)};document.head.append(estilo)})()`);
        const contenidoOriginal = await cdp.evaluar("document.querySelector('.gestion-pagina').innerHTML");
        for (const variante of ['bosque','salvia']) for (const tema of ['light','dark']) {
            await cdp.evaluar(`document.documentElement.dataset.propuestaBarra=${JSON.stringify(variante)};document.documentElement.dataset.bsTheme=${JSON.stringify(tema)};document.activeElement?.blur();scrollTo(0,0)`);
            await cdp.enviar('Input.dispatchMouseEvent',{type:'mouseMoved',x:1400,y:20});
            await esperar(120);
            assert.equal(await cdp.evaluar("Math.round(document.querySelector('.sidebar-animada').getBoundingClientRect().width)"),70);
            await cdp.captura(path.join(salida, `${variante}-${tema}-contraida.png`));
            await cdp.enviar('Input.dispatchMouseEvent',{type:'mouseMoved',x:35,y:32});
            await esperar(120);
            assert.equal(await cdp.evaluar("Math.round(document.querySelector('.sidebar-animada').getBoundingClientRect().width)"),260);
            await cdp.captura(path.join(salida, `${variante}-${tema}-expandida.png`));
            const estilos = await cdp.evaluar(`(()=>{const b=document.querySelector('.sidebar-animada'), a=b.querySelector('a.nav-item-animado:not(.activo)'), s=b.querySelector('.activo');return {fondo:getComputedStyle(b).backgroundColor,texto:getComputedStyle(a).color,icono:getComputedStyle(a.querySelector('i')).color,seleccion:getComputedStyle(s).backgroundColor,textoSeleccion:getComputedStyle(s.querySelector('.nav-texto')).color,acento:getComputedStyle(b).getPropertyValue('--barra-acento').trim()}})()`);
            assert.equal(estilos.icono, estilos.texto);
            const normal = contraste(estilos.texto, estilos.fondo);
            const seleccion = contraste(estilos.textoSeleccion, estilos.seleccion);
            assert.ok(normal >= 4.5, `Texto de ${variante}/${tema}: ${normal}`);
            assert.ok(seleccion >= 4.5, `Selección de ${variante}/${tema}: ${seleccion}`);
            assert.notEqual(estilos.fondo, estilos.seleccion);
            assert.equal(await cdp.evaluar("document.querySelector('.sidebar-animada .activo').getAttribute('aria-current')"),'page');
            await cdp.evaluar("document.activeElement?.blur()");
            await cdp.enviar('Input.dispatchMouseEvent',{type:'mouseMoved',x:1400,y:20});
            // Tab real: el foco visible debe abrir la barra sin depender del puntero.
            await cdp.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
            await cdp.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
            await cdp.evaluar("document.querySelector('.sidebar-animada a.nav-item-animado').focus()");
            const foco = await cdp.evaluar("(()=>{const a=document.activeElement,s=getComputedStyle(a);return {visible:a.matches(':focus-visible'),ancho:s.outlineWidth,color:s.outlineColor,barra:Math.round(a.closest('.sidebar-animada').getBoundingClientRect().width),nombre:a.textContent.trim()}})()");
            assert.equal(foco.visible,true);
            assert.equal(foco.ancho,'3px'); assert.equal(foco.barra,260); assert.ok(foco.nombre);
            const contrasteFoco = contraste(foco.color, estilos.fondo);
            assert.ok(contrasteFoco >= 3);
            await cdp.captura(path.join(salida, `${variante}-${tema}-foco.png`));
            assert.equal(await cdp.evaluar('document.documentElement.scrollWidth<=innerWidth'),true);
            assert.equal(await cdp.evaluar("document.querySelector('.gestion-pagina').innerHTML"),contenidoOriginal);
            // El experimento no altera el menú móvil ni desborda la página pequeña.
            await cdp.enviar('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
            assert.equal(await cdp.evaluar("getComputedStyle(document.querySelector('.sidebar-animada')).display"),'none');
            assert.equal(await cdp.evaluar('document.documentElement.scrollWidth<=innerWidth'),true);
            await cdp.enviar('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
            resultados.push({variante,tema,contraste_texto:Number(normal.toFixed(2)),contraste_seleccion:Number(seleccion.toFixed(2)),contraste_foco:Number(contrasteFoco.toFixed(2)),barra_px:[70,260],teclado:true,movil_sin_desbordamiento:true});
            console.log(variante, tema, resultados.at(-1));
        }
        assert.deepEqual(hashes(),original,'Los archivos habituales deben permanecer intactos');
        fs.writeFileSync(path.join(salida,'index.html'),galeria());
        // Montaje de capturas reales: navegación y comienzo del panel, sin retoques.
        for (const tema of ['light','dark']) {
            const imagenes = ['bosque','salvia'].flatMap(v=>['expandida','contraida'].map(e=>({
                titulo:`${v === 'bosque'?'Verde bosque':'Verde salvia'} · ${e === 'expandida'?'Expandida':'Contraída'}`,
                datos:'data:image/png;base64,'+fs.readFileSync(path.join(salida,`${v}-${tema}-${e}.png`)).toString('base64'),
            })));
            const png = await cdp.evaluar(`(async()=>{const imagenes=${JSON.stringify(imagenes)};const c=document.createElement('canvas');c.width=1400;c.height=1600;const x=c.getContext('2d');x.fillStyle=${JSON.stringify(tema==='light'?'#f3f6f4':'#111b16')};x.fillRect(0,0,c.width,c.height);for(let i=0;i<imagenes.length;i++){const im=new Image();im.src=imagenes[i].datos;await im.decode();const columna=Math.floor(i/2),fila=i%2,izq=columna*700,arriba=fila*800;x.fillStyle=${JSON.stringify(tema==='light'?'#20352a':'#edf5ef')};x.font='600 23px system-ui';x.fillText(imagenes[i].titulo,izq+18,arriba+33);x.drawImage(im,0,0,680,740,izq+10,arriba+50,680,740)}return c.toDataURL('image/png')})()`);
            fs.writeFileSync(path.join(salida,`comparativa-${tema}.png`),Buffer.from(png.split(',')[1],'base64'));
        }
        fs.writeFileSync(path.join(salida,'resultados.json'),JSON.stringify({entorno:'Edge aislado; Django real; SQLite en memoria; red de MongoDB bloqueada',atlas:false,migraciones_ejecutadas:false,skill_instalada:false,archivos_habituales_conservados:true,hashes_antes_y_despues:original,comprobaciones:resultados},null,2));
        console.log('Comparación terminada:',path.join(salida,'index.html'));
    } finally { await navegador.cerrar(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
