// Navegador Edge instalado + CDP nativo de Node; sin dependencias nuevas ni Atlas.
const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const net = require('net');
const {spawn} = require('child_process');
const raiz = path.resolve(__dirname, '..');
const puertoAislado = Number(process.env.AGROKODIT_PUERTO_PRUEBAS || 8001);
if (!Number.isInteger(puertoAislado) || puertoAislado < 1024 || puertoAislado > 65535 || puertoAislado === 8000) throw new Error('Puerto aislado invalido; nunca usar 8000.');
const origenFicticio = 'http://127.0.0.1:' + puertoAislado;
const carpeta = fs.mkdtempSync(path.join(os.tmpdir(), 'agrokodit-responsivo-'));
const pausa = ms => new Promise(resolve => setTimeout(resolve, ms));
let servidor, navegador, conexion, depuracion;
const fallosOffline = {modo: null, acuses: []};
let proxyPWA, origen = origenFicticio;

async function esperar(accion, etiqueta, tiempo = 20000) {
    const inicio = Date.now();
    while (Date.now() - inicio < tiempo) {
        try { const valor = await accion(); if (valor) return valor; } catch (error) {}
        await pausa(100);
    }
    throw new Error('No se pudo completar: ' + etiqueta);
}

class CDP {
    constructor(url) {
        this.ws = new WebSocket(url); this.indice = 0; this.pendientes = new Map();
        this.lista = new Promise((resolve, reject) => { this.ws.onopen = resolve; this.ws.onerror = reject; });
        this.ws.onmessage = mensaje => {
            const datos = JSON.parse(mensaje.data);
            if (!datos.id) { if (this.alEvento) this.alEvento(datos); return; }
            const pendiente = this.pendientes.get(datos.id);
            if (!pendiente) return;
            this.pendientes.delete(datos.id);
            datos.error ? pendiente.reject(new Error(datos.error.message)) : pendiente.resolve(datos.result);
        };
    }
    async enviar(method, params = {}) {
        await this.lista;
        const id = ++this.indice;
        return new Promise((resolve, reject) => {
            const reloj = setTimeout(() => { this.pendientes.delete(id); reject(new Error('CDP agotado: ' + method)); }, 20000);
            this.pendientes.set(id, {resolve: valor => { clearTimeout(reloj); resolve(valor); }, reject: error => { clearTimeout(reloj); reject(error); }});
            this.ws.send(JSON.stringify({id, method, params}));
        });
    }
    async evaluar(expression) {
        const respuesta = await this.enviar('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
        if (respuesta.exceptionDetails) throw new Error(respuesta.exceptionDetails.exception?.description || respuesta.exceptionDetails.text);
        return respuesta.result.value;
    }
}

async function ir(ruta) {
    const marca = 'navegacion-' + Date.now() + '-' + Math.random();
    await conexion.evaluar('window.__pruebaNavegacion=' + JSON.stringify(marca));
    await conexion.enviar('Page.navigate', {url: origen + ruta});
    const destino = new URL(ruta, origen).pathname;
    await esperar(() => conexion.evaluar(`window.__pruebaNavegacion !== ${JSON.stringify(marca)} && document.readyState === "complete" && location.pathname === ${JSON.stringify(destino)} && (Boolean(document.getElementById("contenidoAplicacion")) || location.pathname === '/accounts/login/')`), ruta);
    await esperar(() => conexion.evaluar('typeof bootstrap !== "undefined"'), 'Bootstrap disponible');
}

async function buscarYSeleccionarTrabajador(consulta) {
    await conexion.evaluar(`(() => {document.getElementById('registroManualCosecha').open=true;const c=document.getElementById('buscarTrabajadorTexto');c.value=${JSON.stringify(consulta)};c.dispatchEvent(new Event('input'));document.getElementById('buscarTrabajadorBoton').click();})()`);
    try {
        await esperar(() => conexion.evaluar('document.querySelectorAll("#resultadosBusquedaTrabajador button").length===1'), 'resultado único autorizado de búsqueda');
    } catch (error) {
        console.error('Búsqueda en entorno ficticio:',await conexion.evaluar('({mensaje:document.getElementById("estadoBusquedaTrabajador").textContent,resultados:document.querySelectorAll("#resultadosBusquedaTrabajador button").length})'));
        throw error;
    }
    await conexion.evaluar('document.querySelector("#resultadosBusquedaTrabajador button").click()');
}

async function tamano(ancho) {
    await conexion.enviar('Emulation.setDeviceMetricsOverride', {width: ancho, height: ancho < 992 ? 844 : 900, deviceScaleFactor: 1, mobile: ancho < 992});
    await conexion.enviar('Emulation.setTouchEmulationEnabled', {enabled: ancho < 992});
    await conexion.enviar('Input.dispatchMouseEvent', {type: 'mouseMoved', x: Math.min(ancho - 10, 1000), y: 800});
    await pausa(350);
}

async function entrar(cuenta, preparar = false, recordar = false) {
    await conexion.enviar('Network.clearBrowserCookies');
    await ir('/accounts/login/');
    if (process.argv.includes('--csrf-obsoleto')) {
        await conexion.enviar('Network.setCookie', {name: 'csrftoken', value: 'A'.repeat(32), url: origen + '/', sameSite: 'Lax'});
    }
    assert.strictEqual(await conexion.evaluar('document.querySelectorAll("#formLogin input[type=checkbox]").length'), 1, 'Una sola casilla de sesión');
    assert.ok(await conexion.evaluar('!document.getElementById("formLogin").textContent.includes("Para Planillera/o también prepara")'), 'Login sin explicación bajo la casilla');
    await conexion.evaluar(`document.querySelector('[name="username"]').value=${JSON.stringify(cuenta)};document.querySelector('[name="password"]').value='AgroKODIT-demo-2026!';document.getElementById('mantenerSesionLogin').checked=${preparar || recordar};document.querySelector('form').requestSubmit();`);
    await esperar(() => conexion.evaluar('location.pathname !== "/accounts/login/" && document.readyState === "complete"'), 'login ficticio');
    await esperar(() => conexion.evaluar('Boolean(document.getElementById("contenidoAplicacion")) && typeof bootstrap !== "undefined"'), 'panel cargado');
}

async function sinDesbordamiento(etiqueta) {
    const datos = await conexion.evaluar(`(() => {
        const ancho=innerWidth;
        const fuera=Array.from(document.querySelectorAll('#contenidoAplicacion *')).filter(el=>{
            if(el.closest('.table-responsive') || getComputedStyle(el).visibility === 'hidden')return false;
            const r=el.getBoundingClientRect();
            return r.width>0&&r.height>0&&(r.left < -1 || r.right > ancho+1);
        }).slice(0,8).map(el=>({elemento:el.tagName+'#'+el.id+'.'+el.className,izquierda:el.getBoundingClientRect().left,derecha:el.getBoundingClientRect().right}));
        return {ancho,documento:document.documentElement.scrollWidth,fuera};
    })()`);
    assert.ok(datos.documento <= datos.ancho + 1 && datos.fuera.length === 0, etiqueta + ': desbordamiento ' + JSON.stringify(datos));
}

async function captura(nombre) {
    // El navegador de pruebas puede abrir otra pestaña; activar la nuestra antes de pintar.
    await conexion.enviar('Page.bringToFront');
    const resultado = await conexion.enviar('Page.captureScreenshot', {format: 'png', captureBeyondViewport: false});
    fs.writeFileSync(path.join(carpeta, nombre + '.png'), Buffer.from(resultado.data, 'base64'));
}

async function probarBarraLateral() {
    // Rutas y plantillas Django reales, con cuentas ficticias y SQLite en memoria.
    const activar = async () => {
        await conexion.enviar('Page.bringToFront');
        await esperar(()=>conexion.evaluar('document.visibilityState==="visible"'),'pestaña de ensayo visible');
    };
    await activar();
    await tamano(1440); await entrar('88888888-8');
    const mover = (x, y) => conexion.enviar('Input.dispatchMouseEvent', {type: 'mouseMoved', x, y});
    const clic = async (x, y) => {
        await mover(x, y);
        await conexion.enviar('Input.dispatchMouseEvent', {type: 'mousePressed', x, y, button: 'left', clickCount: 1});
        await conexion.enviar('Input.dispatchMouseEvent', {type: 'mouseReleased', x, y, button: 'left', clickCount: 1});
    };
    const estado = () => conexion.evaluar(`(() => {
        const barra=document.querySelector('.sidebar-animada');
        const contenido=document.getElementById('contenidoAplicacion');
        return {barra:barra.getBoundingClientRect().width,derecha:barra.getBoundingClientRect().right,
            contenido:contenido.getBoundingClientRect().left,fin:contenido.getBoundingClientRect().right,
            hover:barra.matches(':hover'),foco:barra.matches(':focus-within'),
            ancho:innerWidth,documento:document.documentElement.scrollWidth,
            visibilidad:document.visibilityState,ventanaConFoco:document.hasFocus(),
            reloj:performance.now(),timeline:document.timeline.currentTime,
            animaciones:barra.getAnimations().map(a=>({estado:a.playState,tiempo:a.currentTime,inicio:a.startTime,pendiente:a.pending})),
            html:document.documentElement.className};
    })()`);
    const comprobar = async (etiqueta, expandida) => {
        // Edge abre pestañas de bienvenida incluso con --no-first-run. Una página
        // oculta no pinta transiciones: no confundir ese estado con un fallo CSS.
        await activar();
        const estados = [], comienzo = Date.now();
        try {
            await esperar(async()=>{await activar();const actual=await estado();estados.push({ms:Date.now()-comienzo,...actual});return Math.abs(actual.barra-(expandida?260:70))<1;},etiqueta+': transición de ancho',3000);
        } catch (error) {
            console.log('Transiciones observadas: '+JSON.stringify(estados));
            console.log('Estado de barra: '+JSON.stringify(await estado()));
            await captura('barra-fallo');
            throw error;
        }
        const actual = await estado();
        assert.ok(Math.abs(actual.barra-(expandida?260:70))<1, etiqueta+': ancho '+JSON.stringify(actual));
        assert.ok(Math.abs(actual.derecha-actual.contenido)<1, etiqueta+': barra y contenido desincronizados '+JSON.stringify(actual));
        assert.ok(actual.fin<=actual.ancho+1 && actual.documento<=actual.ancho+1, etiqueta+': desbordamiento');
    };
    const fuera = async () => { await clic(700, 35); await mover(1000, 800); };
    const navegar = async ruta => {
        const marca = 'barra-'+Date.now();
        const punto = await conexion.evaluar(`(() => {
            window.__pruebaBarra=${JSON.stringify(marca)};
            const r=document.querySelector('.sidebar-animada a[href=${JSON.stringify(ruta)}]').getBoundingClientRect();
            return {x:32,y:r.top+r.height/2};
        })()`);
        await clic(punto.x, punto.y);
        await esperar(()=>conexion.evaluar(`window.__pruebaBarra!==${JSON.stringify(marca)} && location.pathname===${JSON.stringify(ruta)} && document.readyState==='complete' && Boolean(document.querySelector('.sidebar-animada'))`),'navegar por barra a '+ruta);
        await pausa(350);
        const alCargar=await estado();
        await comprobar('estado nativo tras navegar '+ruta,alCargar.hover||alCargar.foco);
        await mover(1000,800);
        await mover(punto.x,punto.y);
        await comprobar('navegación con puntero '+ruta,true);
    };
    await fuera(); await comprobar('contraída inicial',false);
    // Reproducir la pérdida de visibilidad que invalidaba el ensayo anterior.
    const otra = await conexion.enviar('Target.createTarget',{url:'about:blank',background:false});
    await esperar(()=>conexion.evaluar('document.visibilityState==="hidden"'),'pestaña de ensayo oculta');
    await conexion.evaluar('document.querySelector(\'.sidebar-animada a[href="/predios/"]\').focus()');
    console.log('Reproducción en pestaña oculta: '+JSON.stringify(await estado()));
    await comprobar('foco al recuperar pestaña visible',true);
    assert.strictEqual(await conexion.evaluar('document.visibilityState'),'visible');
    await conexion.enviar('Target.closeTarget',{targetId:otra.targetId});
    await fuera(); await comprobar('contraída tras recuperar pestaña',false);
    // Reproducir el caso sin hover: el foco expandía solo la barra, no el contenido.
    await conexion.evaluar(`document.querySelector('.sidebar-animada a[href="/predios/"]').focus()`);
    await pausa(350);
    if (process.argv.includes('--reproducir-sidebar')) {
        console.log('Estado original con foco y sin hover: '+JSON.stringify(await estado()));
        await captura('barra-antes-foco');
    }
    await comprobar('foco de teclado sin hover',true);
    for (const ancho of [1024,1440]) {
        await tamano(ancho);
        for (const tema of ['light','dark']) {
            if (await conexion.evaluar('document.documentElement.dataset.bsTheme')!==tema) await conexion.evaluar('document.querySelector("[data-tema-toggle]").click()');
            for (const ruta of ['/predios/','/huertos/','/cuarteles/','/trabajadores/']) {
                await fuera(); await comprobar(ruta+' contraída',false);
                await navegar(ruta);
                await mover(1000,800);
                // Algunos navegadores conservan el foco tras navegar: ambos estados son válidos si coinciden.
                const actual=await estado();
                await comprobar(ruta+' al salir con el puntero',actual.foco);
                await conexion.evaluar('document.querySelector(".sidebar-animada a.activo").focus()');
                await comprobar(ruta+' foco sin hover',true);
                // El teclado mantiene la expansión al cambiar el enlace enfocado.
                await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
                await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
                await comprobar(ruta+' Tab entre enlaces',true);
                await fuera(); await comprobar(ruta+' cerrar al salir',false);
                await sinDesbordamiento('barra '+ruta+' '+ancho+' '+tema);
            }
        }
    }
    await mover(30,130); await comprobar('hover sin foco',true);
    // Ambos lados deben desplazarse juntos también durante la transición.
    await mover(1000,800);
    for (let i=0;i<8;i++) {
        const actual=await estado();
        assert.ok(Math.abs(actual.derecha-actual.contenido)<1,'Transición desincronizada '+JSON.stringify(actual));
        await pausa(40);
    }
    await navegar('/predios/'); await navegar('/huertos/');
    await mover(1000,800);
    await conexion.enviar('Page.navigateToHistoryEntry',{entryId:(await conexion.enviar('Page.getNavigationHistory')).entries.at(-2).id});
    await esperar(()=>conexion.evaluar('location.pathname==="/predios/" && document.readyState==="complete"'),'Atrás');
    await pausa(350);
    const restaurado=await estado();
    await comprobar('Atrás conserva distribución',restaurado.hover||restaurado.foco);
    await conexion.enviar('Page.reload');
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && Boolean(document.querySelector(".sidebar-animada"))'),'recarga');
    await pausa(350);
    const recargado=await estado();
    await comprobar('recarga conserva distribución',recargado.hover||recargado.foco);
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    await conexion.evaluar(`document.querySelector('.sidebar-animada a[href="/predios/"]').focus()`);
    await comprobar('movimiento reducido con foco',true);
    await captura('barra-despues-foco');
    for (const ancho of [360,390,768,991]) for (const tema of ['light','dark']) {
        await tamano(ancho);
        await conexion.evaluar('document.documentElement.dataset.bsTheme='+JSON.stringify(tema));
        assert.ok(await conexion.evaluar('getComputedStyle(document.querySelector(".sidebar-animada")).display==="none" && document.getElementById("contenidoAplicacion").getBoundingClientRect().left===0'));
        await conexion.evaluar('document.querySelector(".navbar-toggler").click()');
        await esperar(()=>conexion.evaluar('document.getElementById("menuMovil").classList.contains("show")'),'menú móvil intacto');
        if (ancho===360 || ancho===768) await captura('barra-menu-'+ancho+'-'+tema);
        assert.deepStrictEqual(await conexion.evaluar('Array.from(document.querySelectorAll("#menuMovil .nav-link")).map(e=>e.getAttribute("href"))'),
            ['/', '/predios/', '/huertos/', '/cuarteles/', '/trabajadores/', '/invitaciones/', '/cuadrillas/']);
        await conexion.evaluar('document.querySelector(".navbar-toggler").click()');
        await pausa(350);
        await sinDesbordamiento('menú móvil '+ancho);
    }
    console.log('OK barra lateral: 4 secciones, 1024/1440 px, claro/oscuro, ratón, teclado, transiciones, Atrás y recarga; menú móvil 360/390/768/991 px en ambos temas intacto.');
    console.log('Capturas locales: '+carpeta);
}

async function regresarDeOtraPestana(rol, ancho) {
    const antes = await conexion.evaluar('({ancho:innerWidth,pestana:document.querySelector(".tab-pane.active")?.id||null,html:document.getElementById("contenidoAplicacion").textContent})');
    for (let vuelta = 0; vuelta < 3; vuelta++) {
        const otra = await conexion.enviar('Target.createTarget', {url: 'about:blank', background: false});
        await conexion.enviar('Page.setWebLifecycleState', {state: 'frozen'});
        await pausa(250);
        await conexion.enviar('Page.setWebLifecycleState', {state: 'active'});
        await conexion.enviar('Page.bringToFront');
        await conexion.enviar('Target.closeTarget', {targetId: otra.targetId});
        await esperar(() => conexion.evaluar('document.visibilityState === "visible"'), 'regreso a la pestaña');
        await pausa(750);
        const estado = await conexion.evaluar('({ancho:innerWidth,pestana:document.querySelector(".tab-pane.active")?.id||null,html:document.getElementById("contenidoAplicacion").textContent,opacidad:getComputedStyle(document.getElementById("contenidoAplicacion")).opacity,transformacion:getComputedStyle(document.getElementById("contenidoAplicacion")).transform,animacion:getComputedStyle(document.getElementById("contenidoAplicacion")).animationName})');
        assert.deepStrictEqual({ancho:estado.ancho,pestana:estado.pestana,html:estado.html}, antes);
        assert.ok(Number(estado.opacidad) > .99, 'El contenido quedó transparente al regresar.');
        assert.strictEqual(estado.transformacion, 'none', 'El contenedor no debe retener una capa transformada.');
        assert.strictEqual(estado.animacion, 'none', 'El contenido principal no debe depender de terminar una animación.');
        const imagen = await conexion.enviar('Page.captureScreenshot', {format: 'png', captureBeyondViewport: false});
        const pixeles = await conexion.evaluar(`(async()=>{const imagen=new Image();imagen.src='data:image/png;base64,${imagen.data}';await imagen.decode();const c=document.createElement('canvas');c.width=imagen.width;c.height=imagen.height;const x=c.getContext('2d');x.drawImage(imagen,0,0);const d=x.getImageData(0,0,c.width,c.height).data;let color=0;for(let y=110;y<c.height;y+=4)for(let z=100;z<c.width;z+=4){const i=(y*c.width+z)*4;if(d[i]<220||d[i+1]<220||d[i+2]<220)color++;}return color;})()`);
        assert.ok(pixeles > 30, 'El contenido pintado quedó blanco después de volver, sin cambiar el ancho.');
    }
    console.log('OK regreso de pestaña ' + rol + ' ' + ancho + ' px: sin resize ni pérdida de contenido.');
}

async function probarPWA() {
    // Proxy de pruebas local: cambiar los bytes del worker sin modificar archivos reales.
    const http = require('http');
    let version = 1;
    assert.ok(!process.argv.includes('--worker-css-anterior') || process.argv.includes('--solo-arranque-actualizacion'), 'El worker CSS anterior solo se ensaya en la actualización aislada');
    if (process.argv.includes('--solo-arranque-actualizacion')) fallosOffline.workerAnterior = true;
    if (process.argv.includes('--worker-carcasa-anterior')) fallosOffline.workerCarcasaAnterior = true;
    proxyPWA = http.createServer(async (peticion, respuesta) => {
        try {
            if (peticion.url.startsWith('/planillera/offline/')) (fallosOffline.consultas || (fallosOffline.consultas = [])).push(peticion.url);
            if (fallosOffline.sinRed) { peticion.destroy(); respuesta.destroy(); return; }
            if (peticion.url === '/pwa/entregas/' && fallosOffline.cortarPreparacion) {
                fallosOffline.cortarPreparacion = false; fallosOffline.sinRed = true;
                peticion.destroy(); respuesta.destroy(); return;
            }
            if (peticion.url === '/' && fallosOffline.errorArranque) {
                respuesta.writeHead(502, {'Content-Type': 'text/html'});
                respuesta.end('<html>Intermediario de prueba no disponible</html>'); return;
            }
            if (peticion.url === '/mi-qr/datos/') {
                fallosOffline.consultasQR = (fallosOffline.consultasQR || 0) + 1;
                if (fallosOffline.demoraQR) await pausa(fallosOffline.demoraQR);
                if (fallosOffline.rechazarQR) {
                    respuesta.writeHead(403, {'Content-Type':'application/json'});
                    respuesta.end(JSON.stringify({error:'Rol no autorizado de prueba'})); return;
                }
            }
            if (peticion.url.startsWith('/static/') || peticion.url === '/pwa/mi-qr/') fallosOffline.recursosPublicos = (fallosOffline.recursosPublicos || 0) + 1;
            if (peticion.url === '/planillera/offline/estado/' && fallosOffline.estadoFallido) {
                respuesta.writeHead(503, {'Content-Type': 'application/json'});
                respuesta.end(JSON.stringify({error: 'Conexión temporal de prueba'})); return;
            }
            if (peticion.url === '/planillera/offline/estado/' && fallosOffline.sesionInvalida) {
                respuesta.writeHead(401, {'Content-Type': 'application/json'});
                respuesta.end(JSON.stringify({error: 'Sesión vencida de prueba'})); return;
            }
            if (peticion.url === '/planillera/offline/sincronizar/' && ['html403', 'html500', 'uuid_incorrecto'].includes(fallosOffline.modo)) {
                const modo = fallosOffline.modo;
                respuesta.writeHead(modo === 'html403' ? 403 : modo === 'html500' ? 500 : 200,
                    {'Content-Type': modo === 'uuid_incorrecto' ? 'application/json' : 'text/html'});
                respuesta.end(modo === 'uuid_incorrecto' ? JSON.stringify({confirmado: 'UUID-distinto-de-prueba'}) : '<html>Error ficticio sin detalles privados.</html>'); return;
            }
            if (peticion.url === '/planillera/offline/preparar/' && fallosOffline.errorPreparacion) {
                respuesta.writeHead(503, {'Content-Type': 'application/json'});
                respuesta.end(JSON.stringify({error: 'No se pudo contactar con el servidor para preparar la jornada.'})); return;
            }
            if (peticion.url === '/planillera/offline/sincronizar/' && fallosOffline.modo === 'conflicto') {
                respuesta.writeHead(409, {'Content-Type': 'application/json'});
                respuesta.end(JSON.stringify({error: 'Cambió la tarifa de prueba. Revisa el pendiente.', conflicto: true,
                    anterior: {tarifa: 500, cuartel_id: 1}, actual: {tarifa: 700, cuartel_id: 1}})); return;
            }
            if (peticion.url === '/planillera/offline/sincronizar/' && ['sesion', 'error'].includes(fallosOffline.modo)) {
                respuesta.writeHead(fallosOffline.modo === 'sesion' ? 401 : 503, {'Content-Type': 'application/json'});
                respuesta.end(JSON.stringify({error: fallosOffline.modo === 'sesion' ? 'Sesión expirada de prueba' : 'Error temporal de prueba'})); return;
            }
            if (peticion.url === '/service-worker.js') {
                respuesta.writeHead(200, {'Content-Type': 'application/javascript', 'Cache-Control': 'no-store', 'Service-Worker-Allowed': '/'});
                let fuente = fs.readFileSync(path.join(__dirname, fallosOffline.workerAnterior && !process.argv.includes('--worker-css-anterior') ? 'tests/fixtures/service-worker-v21.js' : 'static/administracion/pwa/service-worker.js'), 'utf8');
                if (fallosOffline.workerCarcasaAnterior) fuente = fs.readFileSync(path.join(raiz, 'pruebas/fixtures/service-worker-v34.js'), 'utf8');
                if (fallosOffline.workerAnterior && process.argv.includes('--worker-css-anterior')) {
                    // Snapshot exacto del worker instalado antes de este ajuste.
                    fuente = fs.readFileSync(path.join(raiz, 'pruebas/fixtures/service-worker-v32.js'), 'utf8');
                }
                respuesta.end(fuente + '\n// Ensayo temporal ' + version);
                return;
            }
            if (fallosOffline.workerAnterior && process.argv.includes('--worker-css-anterior') && ['tema.css?v=tema-a2-1','estilos.css?v=tema-a2-1','movil.css?v=tema-a2-1','planillera.css?v=reportes-1'].some(r=>peticion.url==='/static/administracion/css/'+r)) {
                respuesta.writeHead(200, {'Content-Type':'text/css'});
                respuesta.end(fs.readFileSync(path.join(raiz,'pruebas/fixtures/tema-v32',new URL(peticion.url,origen).pathname.split('/').pop()))); return;
            }
            const cuerpo = []; for await (const parte of peticion) cuerpo.push(parte);
            if (peticion.url === '/planillera/offline/sincronizar/' && fallosOffline.demorarPrimera && !fallosOffline.demorada) {
                fallosOffline.demorada = true; await pausa(7000);
            }
            if (peticion.url === '/planillera/offline/sincronizar/') (fallosOffline.cargas || (fallosOffline.cargas = [])).push(JSON.parse(Buffer.concat(cuerpo).toString()));
            const cabeceras = {...peticion.headers}; delete cabeceras.connection;
            const destino = await fetch(origenFicticio + peticion.url, {method: peticion.method, headers: cabeceras,
                body: ['GET','HEAD'].includes(peticion.method) ? undefined : Buffer.concat(cuerpo), redirect: 'manual'});
            respuesta.statusCode = destino.status;
            for (const [nombre, valor] of destino.headers) {
                if (!['content-length','content-encoding','connection','set-cookie'].includes(nombre)) respuesta.setHeader(nombre, valor);
            }
            const cookies = destino.headers.getSetCookie(); if (cookies.length) respuesta.setHeader('set-cookie', cookies);
            let contenido = Buffer.from(await destino.arrayBuffer());
            if (fallosOffline.workerAnterior && process.argv.includes('--worker-css-anterior') && (destino.headers.get('content-type')||'').includes('text/html')) {
                contenido = Buffer.from(contenido.toString().replaceAll('?v=tema-neutro-2','?v=tema-a2-1').replaceAll('?v=controles-neutros-2','?v=reportes-1'));
            }
            if (peticion.url === '/planillera/offline/preparar/' && destino.ok) {
                const datos = JSON.parse(contenido.toString());
                (fallosOffline.preparaciones || (fallosOffline.preparaciones = [])).push({sinCambios: datos.sin_cambios === true});
            }
            if (peticion.url === '/planillera/' && peticion.method === 'POST' && destino.ok &&
                (destino.headers.get('content-type') || '').includes('application/json')) {
                const acuse = JSON.parse(contenido.toString());
                if (acuse.confirmado) (fallosOffline.acusesNativos || (fallosOffline.acusesNativos = [])).push(acuse);
                if (fallosOffline.perderAcuseRapido) {
                    fallosOffline.perderAcuseRapido = false;
                    respuesta.statusCode = 400;
                    respuesta.end(JSON.stringify({error: 'Acuse perdido tras guardar en el servidor aislado.',
                        error_usuario: 'No se pudo confirmar la entrega. Reintenta la misma operación.',
                        guardado: null, fase: 'respuesta', codigo: 'sin_confirmacion'})); return;
                }
            }
            if (fallosOffline.vaciarSelector && peticion.method === 'GET' && peticion.url === '/planillera/') {
                contenido = Buffer.from(contenido.toString().replace(/(<select\b[^>]*\bname="trabajador"[^>]*>)[\s\S]*?<\/select>/, '$1<option value="">Selecciona un trabajador</option></select>'));
            }
            if (peticion.url === '/planillera/offline/sincronizar/' && destino.ok) {
                fallosOffline.acuses.push(JSON.parse(contenido.toString()));
                if (fallosOffline.modo === 'acuse') {
                    fallosOffline.modo = null;
                    respuesta.statusCode = 503; respuesta.end(JSON.stringify({error: 'Acuse perdido de prueba'})); return;
                }
            }
            respuesta.end(contenido);
        } catch (error) { respuesta.writeHead(502); respuesta.end('Error de proxy local de prueba.'); }
    });
    await new Promise(resolve => proxyPWA.listen(0, '127.0.0.1', resolve));
    origen = 'http://127.0.0.1:' + proxyPWA.address().port;
    await tamano(390); await ir('/accounts/login/');
    await esperar(() => conexion.evaluar('Boolean(navigator.serviceWorker.controller)'), 'worker activo');
    const manifiesto = await conexion.enviar('Page.getAppManifest');
    assert.strictEqual(manifiesto.errors.length, 0);
    const errores = await conexion.enviar('Page.getInstallabilityErrors');
    assert.deepStrictEqual(errores.installabilityErrors, [], 'Criterios de instalación Chromium');
    const datos = await conexion.evaluar('(async()=>{const m=await(await fetch("/manifest.webmanifest")).json();return {nombre:m.name,modo:m.display,iconos:await Promise.all(m.icons.map(i=>new Promise((resolve,reject)=>{const img=new Image();img.onload=()=>resolve([img.naturalWidth,img.naturalHeight]);img.onerror=reject;img.src=i.src;})))};})()');
    assert.strictEqual(datos.nombre, 'AgroKODIT'); assert.strictEqual(datos.modo, 'standalone');
    assert.deepStrictEqual(datos.iconos, [[192,192],[512,512]]);
    if (process.argv.includes('--solo-carcasa-offline')) { await probarCarcasaOffline(); return; }
    if (process.argv.includes('--solo-arranque') || process.argv.includes('--solo-arranque-actualizacion')) { await probarArranqueOffline(); return; }
    if (process.argv.includes('--solo-ajustes')) { await probarAjustesPWA(); return; }
    if (process.argv.includes('--solo-recuperacion')) { await probarRecuperacion(); return; }
    if (process.argv.includes('--solo-turnos')) { await probarTurnos(); return; }
    if (process.argv.includes('--solo-sync-estados')) { await probarEstadosSincronizacion(); return; }
    if (process.argv.includes('--solo-busqueda')) { await entrar('11111111-1', true); await probarBusquedaTrabajador(); return; }
    if (process.argv.includes('--solo-reportes')) { await entrar('11111111-1', true); await probarReportesPreparados(); return; }
    if (process.argv.includes('--solo-flujo-cosechas')) { await entrar('11111111-1', true); await probarFlujoCosechas(); return; }
    if (process.argv.includes('--solo-diagnostico-cosechas')) { await entrar('11111111-1'); await probarDiagnosticoCosechas(); return; }
    if (process.argv.includes('--solo-ui-planillera')) { await entrar('11111111-1', true); await probarUIPlanillera(); return; }
    if (process.argv.includes('--solo-ux-global')) { await probarUXGlobal(); return; }
    if (process.argv.includes('--solo-jornada-ux')) { await probarUXGlobal(true); return; }
    if (process.argv.includes('--medir-qr')) { await medirQR(); return; }
    await entrar('11111111-1', process.argv.includes('--solo-offline'));
    if (process.argv.includes('--solo-offline')) { await probarOffline(); return; }
    const registro = await conexion.evaluar(`(async()=>{const form=document.getElementById('formRegistroCosecha');const datos=new FormData(form);datos.set('trabajador','22222222-2');datos.set('cantidad','1');const primera=await(await fetch(form.action,{method:'POST',body:datos})).text();const segunda=await(await fetch(form.action,{method:'POST',body:datos})).text();return {creada:primera.includes('Entrega registrada: 1 capacho'),reintento:segunda.includes('no se duplicó')};})()`);
    assert.ok(registro.creada && registro.reintento, 'Registro online y reintento con service worker');
    assert.ok(await conexion.evaluar('(async()=>{for(const nombre of await caches.keys()){const c=await caches.open(nombre);if((await c.keys()).some(r=>new URL(r.url).pathname==="/planillera/"))return false;}return true;})()'), 'No cachear páginas privadas');
    assert.deepStrictEqual(await conexion.evaluar('(async()=>{return (await indexedDB.databases()).map(d=>d.name);})()'), ['agrokodit-jornada-v1']);
    await conexion.evaluar(`document.getElementById('id_trabajador').value='44444444-4';document.getElementById('id_trabajador').dispatchEvent(new Event('change'));document.getElementById('id_cantidad').value='7';window.__sinRecargar='original';`);
    version = 2;
    await conexion.evaluar('(async()=>{const r=await navigator.serviceWorker.getRegistration();await r.update();})()');
    await esperar(() => conexion.evaluar('Boolean(document.getElementById("actualizacionAgroKODIT"))'), 'aviso de actualización');
    assert.ok(await conexion.evaluar('window.__sinRecargar==="original" && document.getElementById("id_cantidad").value==="7"'));
    await conexion.evaluar('document.querySelector("#actualizacionAgroKODIT button").click()');
    await esperar(() => conexion.evaluar('document.readyState==="complete" && window.__sinRecargar === undefined && Boolean(document.getElementById("formRegistroCosecha"))'), 'actualización aceptada');
    assert.ok(await conexion.evaluar('(async()=>{for(const nombre of await caches.keys()){const c=await caches.open(nombre);if((await c.keys()).some(r=>new URL(r.url).pathname==="/planillera/"))return false;}return true;})()'), 'La actualización solo guarda recursos públicos');
    console.log('OK PWA: manifest, iconos, actualización con consentimiento, registro online y reintento; sin páginas privadas en CacheStorage.');
}

async function probarEstadosSincronizacion() {
    // Navegador real, IndexedDB real y servicio Django sobre SQLite efímero.
    const pendientes = () => conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,q=db.transaction('pendientes').objectStore('pendientes').getAll();q.onsuccess=()=>{db.close();resolve(q.result);};};})`);
    const envios = () => (fallosOffline.consultas || []).filter(r => r === '/planillera/offline/sincronizar/').length;
    const red = async offline => {
        fallosOffline.sinRed = offline;
        await conexion.enviar('Network.emulateNetworkConditions', {offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1});
        await esperar(() => conexion.evaluar(`navigator.onLine === ${!offline}`), 'conectividad de prueba');
    };
    const enviar = valor => conexion.evaluar(`document.getElementById('id_trabajador').value=${JSON.stringify(valor)};document.getElementById('id_trabajador').dispatchEvent(new Event('change'));document.getElementById('formRegistroCosecha').requestSubmit();`);
    const eventos = () => conexion.evaluar(`for(let i=0;i<5;i++){window.dispatchEvent(new Event('online'));document.dispatchEvent(new Event('visibilitychange'));}document.getElementById('sincronizarEntregas').click();`);
    const reabrir = async offline => {
        const anterior = conexion, nueva = await anterior.enviar('Target.createTarget', {url: 'about:blank'});
        const lista = await (await fetch('http://127.0.0.1:' + depuracion + '/json/list')).json();
        const vieja = lista.find(p => p.webSocketDebuggerUrl === anterior.ws.url);
        conexion = new CDP(lista.find(p => p.id === nueva.targetId).webSocketDebuggerUrl);
        await conexion.enviar('Page.enable'); await conexion.enviar('Network.enable'); await red(offline);
        if (vieja) await conexion.enviar('Target.closeTarget', {targetId: vieja.id});
        anterior.ws.close(); await conexion.enviar('Page.bringToFront'); await ir('/planillera/');
    };
    let errorInyeccion = null;
    const fallarLocal = async (eliminar = false) => {
        // Inyectar en el documento que inicia el POST, después de cualquier
        // transición carcasa pública -> página autenticada.
        const actual = conexion;
        let aplicada = false;
        actual.alEvento = evento => {
            if (evento.method !== 'Fetch.requestPaused') return;
            const {requestId, request} = evento.params;
            (async () => {
                try {
                    if (request.method === 'POST' && !aplicada) {
                        await actual.evaluar(`(() => {
        const put=IDBObjectStore.prototype.put,eliminar=IDBObjectStore.prototype.delete;
        IDBObjectStore.prototype.put=function(...args){if(this.name==='jornadas'&&window.__fallarJornada){window.__abortosJornada++;this.transaction.abort();return;}return put.apply(this,args);};
        IDBObjectStore.prototype.delete=function(...args){if(this.name==='pendientes'&&window.__fallarEliminacion){window.__abortosEliminacion++;this.transaction.abort();return;}return eliminar.apply(this,args);};
        window.__fallarJornada=true;window.__fallarEliminacion=${eliminar};
        window.__abortosJornada=0;window.__abortosEliminacion=0;
    })()`);
                        aplicada = true;
                    }
                } catch (error) { errorInyeccion = error.name; }
                finally { await actual.enviar('Fetch.continueRequest', {requestId}); }
            })().catch(error => { errorInyeccion = error.name; });
        };
        await actual.enviar('Fetch.enable', {patterns: [
            {urlPattern: origen + '/planillera/offline/sincronizar/'},
            {urlPattern: origen + '/planillera/'},
        ]});
    };
    await entrar('11111111-1', true);
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Jornada preparada")'), 'jornada', 60000);
    const catalogo = await conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,q=db.transaction('jornadas').objectStore('jornadas').getAll();q.onsuccess=()=>{db.close();resolve(q.result[0].jornada.trabajadores);};};})`);
    await eventos(); await pausa(400);
    assert.strictEqual(envios(), 0, 'Abrir o recuperar internet con cero pendientes no envía cosechas');
    console.log('OK cola vacía: botón inactivo y ningún envío automático.');

    await red(true); await enviar(catalogo[0].qr);
    await esperar(async () => (await pendientes()).length === 1, 'capacho guardado offline');
    const original = (await pendientes())[0];
    await reabrir(true);
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Pendientes: 1")'), 'reapertura conserva la entrega');
    assert.deepStrictEqual((await pendientes())[0], original);
    await fallarLocal();
    fallosOffline.modo = 'error'; await red(false);
    await esperar(() => conexion.evaluar('document.getElementById("avisoJornada").classList.contains("text-bg-danger") && document.getElementById("diagnosticoSincronizacion").textContent.includes("HTTP 503")'), 'fallo real visible');
    assert.ok(await conexion.evaluar('document.getElementById("textoAvisoJornada").textContent.includes("servidor no está disponible") && !document.getElementById("textoAvisoJornada").textContent.includes("HTTP")'));
    assert.strictEqual((await pendientes())[0].uuid, original.uuid);
    assert.strictEqual(fallosOffline.acuses.length, 0);
    fallosOffline.modo = null; fallosOffline.demorarPrimera = true;
    await esperar(() => fallosOffline.demorada, 'reintento automático sin cerrar la PWA');
    await eventos();
    // Otra ventana intenta la misma cola mientras la primera espera el POST.
    await conexion.evaluar(`const f=document.createElement('iframe');f.id='otraPlanilleraPrueba';f.src='/planillera/';document.body.append(f);`);
    await esperar(() => conexion.evaluar(`document.getElementById('otraPlanilleraPrueba').contentDocument?.getElementById('diagnosticoSincronizacion')?.textContent.includes('Otra ventana')`), 'bloqueo de sincronización entre ventanas');
    await esperar(async () => (await pendientes()).length === 0, 'acuse confirmado pese a fallo secundario de IndexedDB');
    await esperar(() => conexion.evaluar('document.getElementById("avisoJornada").classList.contains("text-bg-success") && document.getElementById("textoAvisoJornada").textContent === "Sincronización completada."'), 'confirmación verde, sin falso error por HTTP');
    assert.strictEqual(envios(), 2, 'Un fallo 503 y un reintento; eventos concurrentes no crean POST adicionales');
    assert.deepStrictEqual(fallosOffline.acuses.map(a => [a.confirmado, a.creado]), [[original.uuid, true]]);
    assert.strictEqual(errorInyeccion, null);
    assert.ok(await conexion.evaluar('window.__abortosJornada > 0'), 'El fallo de IndexedDB realmente ocurrió en el documento vigente');
    assert.ok(await conexion.evaluar('/actualización secundaria.*fallida/.test(document.getElementById("diagnosticoSincronizacion").textContent)'));
    await conexion.evaluar('document.getElementById("otraPlanilleraPrueba").remove()');
    const consultasAntes = fallosOffline.consultas.length, enviosVaciosAntes = envios();
    await eventos(); await pausa(3400);
    // Actualizar el catálogo autorizado sí puede consultar sesión con la cola vacía.
    // La sincronización de cosechas continúa sin hacer solicitudes en ese caso.
    assert.strictEqual(envios(), enviosVaciosAntes, 'Con cero pendientes no se sincronizan cosechas');
    const actualizaciones = fallosOffline.consultas.slice(consultasAntes);
    assert.ok(actualizaciones.every(r=>/\/(estado|preparar)\/$/.test(r)));
    assert.ok(actualizaciones.filter(r=>r.endsWith('/preparar/')).length<=1, 'Actualización de datos coalescida');
    console.log('OK escenario Android: cierre/reapertura, 503, reintento automático, dos ventanas, acuse real, fallo local secundario y éxito verde sin duplicados.');

    // Un fallo de estado al abrir con cola vacía es diagnóstico, no entrega fallida.
    fallosOffline.estadoFallido = true; await reabrir(false);
    await esperar(() => conexion.evaluar('document.getElementById("diagnosticoSincronizacion").textContent.includes("HTTP 503")'), 'diagnóstico de conexión sin pendientes');
    assert.ok(await conexion.evaluar('!document.getElementById("avisoJornada").classList.contains("text-bg-danger")'));
    assert.strictEqual(envios(), 2);
    fallosOffline.estadoFallido = false;
    await ir('/planillera/');
    await esperar(() => conexion.evaluar('document.getElementById("diagnosticoSincronizacion").textContent.includes("Trazabilidad informada")'), 'sesión restaurada');

    // Si falla la eliminación local tras el acuse, conservar ese acuse y el UUID.
    await red(true); await enviar(catalogo[1].qr);
    await esperar(async () => (await pendientes()).length === 1, 'segundo trabajador offline');
    const segundo = (await pendientes())[0];
    await fallarLocal(true);
    await red(false);
    await esperar(async () => (await pendientes())[0]?.acuse_uuid === segundo.uuid, 'acuse guardado antes de retirar el pendiente');
    await esperar(() => conexion.evaluar('!document.getElementById("sincronizarEntregas").textContent.includes("Sincronizando") && document.getElementById("estadoJornada").textContent.includes("Confirmados por actualizar: 1")'), 'contador distingue cosecha ya confirmada');
    assert.ok(await conexion.evaluar('document.getElementById("avisoJornada").classList.contains("text-bg-warning") && !document.getElementById("avisoJornada").classList.contains("text-bg-danger")'));
    assert.strictEqual(errorInyeccion, null);
    assert.ok(await conexion.evaluar('window.__abortosEliminacion > 0'), 'La limpieza local realmente falló tras el acuse');
    const enviosAntes = envios();
    await reabrir(true);
    await esperar(async () => (await pendientes()).length === 0, 'retirada local del acuse persistido después de reabrir offline');
    assert.strictEqual(envios(), enviosAntes, 'Un acuse persistido solo se finaliza localmente, sin repetir el envío');
    await red(false); await eventos(); await pausa(400);
    assert.strictEqual(envios(), enviosAntes);
    assert.strictEqual(fallosOffline.acuses.length, 2);
    assert.ok(fallosOffline.acuses.every(a => a.creado));
    console.log('OK fallo al retirar de IndexedDB: acuse permanente, contador correcto, sin rojo y recuperación al reabrir sin reenviar ni borrar otros datos.');
    await esperar(() => conexion.evaluar("document.readyState==='complete' && document.getElementById('jornadaOffline')?.dataset.publica!=='si' && window.AgroJornada && !window.AgroJornada.usarCatalogo()"), 'documento online vigente antes del registro directo');
    const trabajadorOnline = await conexion.evaluar(`Object.entries(JSON.parse(document.getElementById('datosTrabajadoresCosecha').textContent)).find(([,dato])=>dato.qr_uuid===${JSON.stringify(catalogo[2].qr)})?.[0]`);
    assert.ok(trabajadorOnline, 'El tercer trabajador existe en el formulario online autorizado');
    assert.ok(await conexion.evaluar(`Array.from(document.getElementById('id_trabajador').options).some(o=>o.value===${JSON.stringify(trabajadorOnline)})`));
    await fallarLocal(); await enviar(trabajadorOnline);
    await esperar(() => conexion.evaluar('document.getElementById("diagnosticoSincronizacion").textContent.includes("Entrega confirmada; actualización secundaria fallida")'), 'fallo secundario después del registro online directo');
    assert.strictEqual(errorInyeccion, null);
    assert.ok(await conexion.evaluar('window.__abortosJornada > 0'), 'Fallo secundario online realmente inyectado');
    assert.strictEqual((await pendientes()).length, 0);
    assert.strictEqual(fallosOffline.acuses.length, 3);
    assert.ok(await conexion.evaluar('document.getElementById("avisoJornada").classList.contains("text-bg-success") && document.getElementById("textoAvisoJornada").textContent === "Entrega registrada."'));
    console.log('OK online directo: Django confirma y un fallo posterior del catálogo no crea un pendiente ni muestra rojo.');
}

async function probarTurnos() {
    await entrar('11111111-1', true);
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Jornada preparada")'), 'jornada', 60000);
    const enviar = rut => conexion.evaluar(`document.getElementById('id_trabajador').value=${JSON.stringify(rut)};document.getElementById('id_trabajador').dispatchEvent(new Event('change'));document.getElementById('formRegistroCosecha').requestSubmit();`);
    fallosOffline.demorarPrimera = true;
    await enviar('22222222-2');
    await esperar(() => conexion.evaluar('!document.getElementById("botonRegistrarCosecha").disabled && document.getElementById("id_trabajador").value === ""'), 'Juan en vuelo sin bloqueo global');
    await enviar('99999999-9');
    await esperar(() => fallosOffline.acuses.length === 1, 'Pedro confirmado antes que Juan');
    assert.ok(await conexion.evaluar('document.getElementById("confirmacionesEntregas").textContent.includes("Pedro ficticio")'));
    await esperar(() => fallosOffline.acuses.length === 2, 'Juan confirmado');
    await conexion.evaluar(`document.getElementById('id_trabajador').value='22222222-2';document.getElementById('id_trabajador').dispatchEvent(new Event('change'));`);
    await esperar(() => conexion.evaluar('document.getElementById("cuentaEntrega").textContent.includes("en ")'), 'cuenta regresiva solo Juan');
    await conexion.evaluar(`document.getElementById('id_trabajador').value='10101010-1';document.getElementById('id_trabajador').dispatchEvent(new Event('change'));`);
    await esperar(() => conexion.evaluar('document.getElementById("cuentaEntrega").textContent === ""'), 'Luz sin cooldown ajeno');
    const qrLuz = await conexion.evaluar('JSON.parse(document.getElementById("datosTrabajadoresCosecha").textContent)["10101010-1"].qr_uuid');
    fallosOffline.sinRed = true;
    await conexion.enviar('Network.emulateNetworkConditions', {offline:true,latency:0,downloadThroughput:-1,uploadThroughput:-1});
    await esperar(() => conexion.evaluar('!navigator.onLine'), 'sin red');
    await enviar(qrLuz);
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Pendientes: 1")'), 'Luz guardada offline');
    await enviar(qrLuz); await enviar(qrLuz);
    await pausa(200);
    assert.ok(await conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Pendientes: 1")'));
    await ir('/planillera/');
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Pendientes: 1")'), 'reapertura conserva UUID');
    fallosOffline.sinRed = false;
    await conexion.enviar('Network.emulateNetworkConditions', {offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Pendientes: 0")'), 'Luz sincronizada');
    assert.strictEqual(fallosOffline.acuses.length, 3);
    console.log('OK turnos: Juan lento no bloquea Pedro, cuenta individual, Luz offline, doble clic, reapertura y sincronización sin duplicados.');
}

async function probarRecuperacion() {
    const pendientes = () => conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const q=r.result.transaction('pendientes').objectStore('pendientes').getAll();q.onsuccess=()=>resolve(q.result);};})`);
    const red = async offline => {
        fallosOffline.sinRed = offline;
        await conexion.enviar('Network.emulateNetworkConditions', {offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1});
        await esperar(() => conexion.evaluar(`navigator.onLine === ${!offline}`), 'red real y del worker');
    };
    await entrar('11111111-1', true);
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Jornada preparada")'), 'preparación', 60000);
    assert.ok(await conexion.evaluar(`!document.getElementById('diagnosticoSincronizacion').closest('details').open && Boolean(document.getElementById('avisoJornada'))`));
    await conexion.evaluar(`document.getElementById('id_trabajador').value='22222222-2';document.getElementById('id_trabajador').dispatchEvent(new Event('change'));document.getElementById('formRegistroCosecha').requestSubmit();`);
    await esperar(() => conexion.evaluar('document.getElementById("mensajeOffline").textContent.includes("Entrega confirmada por Django")'), 'registro online directo');
    assert.ok(await conexion.evaluar(`document.getElementById('avisoJornada').classList.contains('text-bg-success') && document.getElementById('textoAvisoJornada').textContent === 'Entrega registrada.'`));
    assert.strictEqual((await pendientes()).length, 0, 'Online confirmado no pasa por la cola');
    assert.strictEqual(fallosOffline.acuses[0].creado, true);
    const envio = fallosOffline.cargas[0];
    await red(true);
    // Dos filas del formato antiguo: sin nombre, cantidad ni estado. Una perdió su acuse.
    const antiguos = await conexion.evaluar(`(async()=>{const envio=${JSON.stringify(envio)};return await new Promise(resolve=>{
        const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,tx=db.transaction(['meta','pendientes'],'readwrite'),q=tx.objectStore('meta').get('activa');
        q.onsuccess=()=>{const a={uuid:envio.uuid,propietario:q.result,firma:envio.firma,qr:envio.qr,fecha:envio.fecha,tarifa:500};
        const b={...a,uuid:crypto.randomUUID(),fecha:new Date(Date.parse(a.fecha)+60000).toISOString()};tx.objectStore('pendientes').add(a);tx.objectStore('pendientes').add(b);tx.oncomplete=()=>resolve([a,b]);};};});})()`);
    await ir('/planillera/');
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Pendientes: 2")'), 'reapertura conserva dos filas antiguas');
    assert.deepStrictEqual(await pendientes(), [...antiguos].sort((a,b)=>a.uuid.localeCompare(b.uuid)));
    assert.ok(await conexion.evaluar('document.getElementById("listaPendientes").textContent.includes("Trabajador de demostración") && !document.getElementById("listaPendientes").textContent.includes("22222222-2")'));
    await conexion.evaluar(`document.getElementById('id_trabajador').value=${JSON.stringify(envio.qr)};document.getElementById('id_trabajador').dispatchEvent(new Event('change'));`);
    assert.ok(await conexion.evaluar('!document.getElementById("huertoEntrega").textContent.includes("Código") && document.getElementById("cuartelEntrega").textContent.includes("Cuartel de demostración")'));
    fallosOffline.modo = 'html403'; await red(false);
    await pausa(300);
    assert.strictEqual((await pendientes()).length, 2, 'No se envían filas antiguas automáticamente');
    for (const [modo, texto] of [['html403','HTTP 403'], ['html500','HTTP 500'], ['uuid_incorrecto','UUID']]) {
        fallosOffline.modo = modo;
        await conexion.evaluar('document.getElementById("sincronizarEntregas").click()');
        await esperar(() => conexion.evaluar(`!document.getElementById('sincronizarEntregas').disabled && document.getElementById('diagnosticoSincronizacion').textContent.includes(${JSON.stringify(texto)})`), 'diagnóstico ' + modo);
        const actuales = await pendientes(); assert.strictEqual(actuales.length, 2);
        for (const original of antiguos) {
            const actual = actuales.find(p=>p.uuid===original.uuid);
            for (const campo of Object.keys(original)) assert.strictEqual(actual[campo], original[campo], 'Inmutable: ' + campo);
        }
    }
    fallosOffline.modo = null;
    await conexion.evaluar('document.getElementById("sincronizarEntregas").click()');
    await esperar(async () => (await pendientes()).length === 0, 'dos UUID confirmados sin regenerarlos');
    assert.deepStrictEqual(fallosOffline.acuses.slice(-2).map(a=>a.creado), [false, true]);
    const permitidos = new Set(antiguos.map(p=>p.uuid));
    assert.ok(fallosOffline.cargas.every(p=>permitidos.has(p.uuid)), 'Reintentar conserva exactamente los UUID originales');
    console.log('OK recuperación: online directo sin cola, dos pendientes antiguos intactos, reapertura offline, nombres sin RUT, 403 HTML/CSRF, 500 HTML, acuse incorrecto y confirmación idempotente de ambos UUID.');
}

async function probarAjustesPWA() {
    const red = async offline => {
        fallosOffline.sinRed = offline;
        await conexion.enviar('Network.emulateNetworkConditions', {offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1});
        await esperar(() => conexion.evaluar(`navigator.onLine === ${!offline}`), 'conectividad del ensayo');
    };
    await entrar('22222222-2', false, true);
    await esperar(() => conexion.evaluar('Boolean(document.querySelector("#miCodigoQR svg")) && Boolean(localStorage.getItem("agrokodit-mi-qr-v1"))'), 'QR propio preparado', 60000);
    const propio = await conexion.evaluar('JSON.parse(localStorage.getItem("agrokodit-mi-qr-v1"))');
    assert.deepStrictEqual(Object.keys(propio).sort(), ['hasta', 'qr']);
    assert.strictEqual((fallosOffline.consultas || []).length, 0, 'El temporero no descarga jornadas ni trabajadores');
    const cookies = await conexion.enviar('Network.getCookies');
    const sesion = cookies.cookies.find(c => c.name === 'sessionid');
    assert.ok(sesion.expires > Date.now()/1000 && sesion.expires <= Date.now()/1000 + 86400);
    const decodificado = await conexion.evaluar(`(async()=>{
        (0,eval)(await(await fetch('/static/administracion/vendor/jsQR.js')).text());
        const svg=document.querySelector('#miCodigoQR svg'); const img=new Image();
        img.src='data:image/svg+xml;base64,'+btoa(new XMLSerializer().serializeToString(svg)); await img.decode();
        const c=document.createElement('canvas');c.width=c.height=640;const x=c.getContext('2d');x.fillStyle='white';x.fillRect(0,0,640,640);x.drawImage(img,0,0,640,640);
        return jsQR(x.getImageData(0,0,640,640).data,640,640)?.data;
    })()`);
    assert.strictEqual(decodificado, propio.qr, 'El QR legible contiene solamente el UUID permanente');
    await sinDesbordamiento('QR propio móvil');
    await red(true); await ir('/mi-qr/');
    await esperar(() => conexion.evaluar('Boolean(document.querySelector("#miCodigoQR svg"))'), 'QR propio sin internet');
    assert.ok(await conexion.evaluar(`Boolean(document.querySelector('nav[aria-label="Navegación local sin conexión"]')) && !document.querySelector('[name=csrfmiddlewaretoken]')`));
    await ir('/');
    await esperar(() => conexion.evaluar('Boolean(document.querySelector("#miCodigoQR svg"))'), 'inicio de PWA temporero offline');
    assert.strictEqual(await conexion.evaluar('Boolean(document.getElementById("formRegistroCosecha"))'), false);
    await red(false); await ir('/');
    await conexion.evaluar('document.querySelector("#menuCuenta form").requestSubmit()');
    await esperar(() => conexion.evaluar('location.pathname === "/accounts/login/" && !localStorage.getItem("agrokodit-mi-qr-v1")'), 'logout retira el QR local');
    fallosOffline.vaciarSelector = true;
    await entrar('11111111-1', true);
    await esperar(() => conexion.evaluar('document.getElementById("diagnosticoJornada").textContent.includes("disponibles offline: 3") && document.getElementById("id_trabajador").options.length > 1'), 'hidratar selector individual y colectivo desde IndexedDB con HTML inicial vacío', 60000);
    assert.ok(await conexion.evaluar('Array.from(document.getElementById("id_trabajador").options).some(o=>/^[0-9a-f-]{36}$/.test(o.value))'));
    await conexion.evaluar('document.getElementById("prepararJornada").click()');
    await esperar(() => conexion.evaluar('!document.getElementById("prepararJornada").disabled && document.getElementById("id_trabajador").options.length > 1'), 'renovar conserva selector actualizado');
    await red(true); await ir('/planillera/');
    await esperar(() => conexion.evaluar('document.getElementById("id_trabajador").options.length > 1'), 'catálogo offline autorizado');
    assert.ok(await conexion.evaluar('document.querySelectorAll(".navegacion-inferior [data-seccion]").length===2 && !document.querySelector("[data-seccion=pendientes]")'));
    await conexion.evaluar(`document.querySelector('#entregasPendientes > summary').click()`);
    assert.ok(await conexion.evaluar('document.getElementById("entregasPendientes").open'));
    console.log('OK ajustes: sesión limitada de temporero, solo QR propio decodificable, reapertura offline, logout, navbar local y catálogo renovado con HTML inicialmente vacío.');
}

async function probarReportesPreparados() {
    const pendientes = () => conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,q=db.transaction('pendientes').objectStore('pendientes').getAll();q.onsuccess=()=>{db.close();resolve(q.result);};};})`);
    const red = async offline => {
        fallosOffline.sinRed=offline;
        await conexion.enviar('Network.emulateNetworkConditions',{offline,latency:0,downloadThroughput:-1,uploadThroughput:-1});
        await esperar(()=>conexion.evaluar(`navigator.onLine===${!offline}`),'conectividad de reportes');
    };
    await esperar(()=>conexion.evaluar('document.getElementById("preparacionVisible").textContent==="Listo para trabajar sin conexión"'),'preparación de ensayo de reportes',60000);
    await conexion.evaluar(`(()=>{const m=document.getElementById('registroManualCosecha');m.open=true;const c=document.getElementById('buscarTrabajadorTexto');c.value='Integrante';c.dispatchEvent(new Event('input'));document.getElementById('buscarTrabajadorBoton').click();})()`);
    await esperar(()=>conexion.evaluar('document.querySelectorAll("#resultadosBusquedaTrabajador button").length===2'),'homónimos autorizados con cuadrilla y cuartel');
    assert.ok(await conexion.evaluar('Array.from(document.querySelectorAll("#resultadosBusquedaTrabajador button")).every(b=>b.textContent.includes("Cuadrilla de demostración")&&b.textContent.includes("Cuartel de cuadrilla"))'));
    await conexion.evaluar(`(()=>{const c=document.getElementById('buscarTrabajadorTexto');c.value='Vecino';c.dispatchEvent(new Event('input'));document.getElementById('buscarTrabajadorBoton').click();})()`);
    await esperar(()=>conexion.evaluar('document.getElementById("estadoBusquedaTrabajador").textContent.startsWith("Hay trabajadores registrados")'),'aviso de asignaciones ajenas sin perfiles');
    assert.strictEqual(await conexion.evaluar('document.querySelectorAll("#resultadosBusquedaTrabajador button").length'),0);
    for (const rut of ['66666666-6','77777777-7']) {
        await buscarYSeleccionarTrabajador(rut);
        await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
        await esperar(()=>conexion.evaluar('document.getElementById("id_trabajador").value==="" && !document.getElementById("botonRegistrarCosecha").disabled'),'confirmar aporte ficticio');
    }
    await esperar(async()=>(await pendientes()).length===0,'aportes confirmados sin pendientes');
    await conexion.evaluar('document.getElementById("cuadrillas-tab").click()');
    await esperar(()=>conexion.evaluar('document.getElementById("indicadoresCuadrilla").innerText.includes("2") && document.querySelectorAll(".resumen-jornada-dato").length===4'),'resumen actualizado sin recargar formulario');
    assert.ok(await conexion.evaluar('document.querySelector(".estado-ganancias").textContent.includes("pendiente de cierre")'));
    await conexion.evaluar('document.querySelector(".formBinCuadrilla [value=bin]").click()');
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && document.getElementById("binesCompletadosHoy")?.textContent==="1" && Boolean(document.getElementById("abrirFinalizarJornada"))'),'bin independiente y botón visible al final');
    const revisionUrl = await conexion.evaluar('document.getElementById("formFinalizarJornada").dataset.revisionUrl');
    const previo = await conexion.evaluar(`fetch(${JSON.stringify(revisionUrl+'?formato=pdf')}).then(async r=>({estado:r.status,pdf:(await r.text()).startsWith('%PDF-1.4')}))`);
    assert.deepStrictEqual(previo,{estado:200,pdf:true});
    assert.ok(await conexion.evaluar('!document.querySelector(".formBinCuadrilla [value=bin]").disabled'),'Descargar preliminar no cierra');
    await conexion.evaluar('document.getElementById("entregas-tab").click()');
    await red(true); await buscarYSeleccionarTrabajador('99999999-9');
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(async()=>(await pendientes()).length===1,'pendiente para impedir cierre');
    const uuidPendiente=(await pendientes())[0].uuid;
    const catalogoPrevioAlCierre = await conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const q=r.result.transaction('jornadas').objectStore('jornadas').getAll();q.onsuccess=()=>resolve(q.result[0]);};})`);
    await conexion.evaluar('document.getElementById("cuadrillas-tab").click();document.getElementById("abrirFinalizarJornada").click()');
    await esperar(()=>conexion.evaluar('document.getElementById("avisoFinalizarJornada").textContent.includes("Sincroniza") && document.getElementById("confirmarFinalizarJornada").disabled'),'cierre bloqueado con pendiente local');
    assert.strictEqual((await pendientes())[0].uuid,uuidPendiente);
    await conexion.evaluar('bootstrap.Modal.getInstance(document.getElementById("modalFinalizarJornada")).hide()');
    await esperar(()=>conexion.evaluar('getComputedStyle(document.getElementById("modalFinalizarJornada")).display==="none"'),'confirmación cerrada antes de reabrir');
    await red(false);
    await esperar(async()=>(await pendientes()).length===0,'sincronizar pendiente sin cambiar UUID',60000);
    await conexion.evaluar('document.getElementById("abrirFinalizarJornada").click()');
    await esperar(()=>conexion.evaluar('!document.getElementById("confirmarFinalizarJornada").disabled'),'revisión con servidor y cola vacía de este dispositivo');
    assert.ok(await conexion.evaluar('document.getElementById("avisoFinalizarJornada").textContent.includes("solo comprueba este dispositivo")'));
    for(const tema of ['light','dark']) {
        await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
        for(const ancho of [320,390,768,1440]) {await tamano(ancho);await sinDesbordamiento('cierre preparado '+tema+' '+ancho);}
    }
    await conexion.evaluar('document.querySelector("#formFinalizarJornada [name=confirmar]").checked=true;document.querySelector("#formFinalizarJornada [name=otros_dispositivos]").checked=true;document.getElementById("formFinalizarJornada").requestSubmit();document.getElementById("formFinalizarJornada").requestSubmit()');
    await esperar(()=>conexion.evaluar('location.pathname==="/reportes-jornada/" && document.readyState==="complete"'),'cierre único e informe disponible');
    const pdfUrl=await conexion.evaluar("document.querySelector('article.card a').getAttribute('href')");
    const pdf=await conexion.evaluar(`fetch(${JSON.stringify(pdfUrl)}).then(async r=>({estado:r.status,tipo:r.headers.get('content-type'),privado:r.headers.get('cache-control').includes('no-store'),texto:await r.text()}))`);
    assert.strictEqual(pdf.estado,200);assert.strictEqual(pdf.tipo,'application/pdf');assert.ok(pdf.privado);
    assert.ok(pdf.texto.startsWith('%PDF-1.4') && pdf.texto.includes('CONFIRMADA'));
    assert.strictEqual(await conexion.evaluar('document.querySelectorAll("article.card").length'),1);
    await ir('/planillera/');
    await red(true);
    // Reproducir un catálogo anterior al cierre, conservando la marca de cierre local.
    await conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const tx=r.result.transaction('jornadas','readwrite');tx.objectStore('jornadas').put(${JSON.stringify(catalogoPrevioAlCierre)});tx.oncomplete=()=>resolve(true);};})`);
    await ir('/planillera/');await buscarYSeleccionarTrabajador('66666666-6');
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(()=>conexion.evaluar('document.getElementById("explicacionRegistroCosecha").textContent.includes("ya está cerrada")'),'catálogo antiguo no registra después del cierre conocido por este dispositivo');
    assert.strictEqual((await pendientes()).length,0,'No crear otra entrega pendiente tras un cierre conocido');
    await red(false);
    await entrar('88888888-8');await ir('/reportes-jornada/');
    assert.strictEqual(await conexion.evaluar('document.querySelectorAll("article.card").length'),1,'Administrador consulta la misma instantánea');
    assert.strictEqual(await conexion.evaluar(`fetch(${JSON.stringify(pdfUrl)}).then(r=>r.status)`),200);
    console.log('OK reportes SOLO SQLite: nombres coincidentes autorizados y aviso ajeno, resumen vivo, PDF preliminar sin cierre, bloqueo por pendiente, UUID conservado, cierre confirmado único, PDF privado y acceso del administrador; móvil/escritorio claro/oscuro.');
}

async function probarBusquedaTrabajador() {
    const datosLocales = almacen => conexion.evaluar(`new Promise((resolve,reject)=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,q=db.transaction(${JSON.stringify(almacen)}).objectStore(${JSON.stringify(almacen)}).getAll();q.onsuccess=()=>{db.close();resolve(q.result);};q.onerror=reject;};r.onerror=reject;})`);
    const guardarCatalogo = valor => conexion.evaluar(`new Promise((resolve,reject)=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,t=db.transaction('jornadas','readwrite');t.objectStore('jornadas').put(${JSON.stringify(valor)});t.oncomplete=()=>{db.close();resolve(true);};t.onerror=reject;};})`);
    const red = async offline => {
        fallosOffline.sinRed = offline;
        await conexion.enviar('Network.emulateNetworkConditions', {offline,latency:0,downloadThroughput:-1,uploadThroughput:-1});
        await esperar(()=>conexion.evaluar(`navigator.onLine===${!offline}`),'conectividad de búsqueda');
    };
    const consultar = async texto => {
        await conexion.evaluar(`(()=>{document.getElementById('registroManualCosecha').open=true;const campo=document.getElementById('buscarTrabajadorTexto');campo.value=${JSON.stringify(texto)};campo.dispatchEvent(new Event('input'));document.getElementById('buscarTrabajadorBoton').click();})()`);
        await esperar(()=>conexion.evaluar('!document.getElementById("buscarTrabajadorBoton").disabled && document.getElementById("estadoBusquedaTrabajador").textContent!=="Buscando…"'),'búsqueda terminada');
        return conexion.evaluar('document.getElementById("estadoBusquedaTrabajador").textContent');
    };
    await esperar(()=>conexion.evaluar('document.getElementById("preparacionVisible").textContent==="Listo para trabajar sin conexión"'),'catálogo de búsqueda preparado',60000);
    for (const [entrada, esperado] of [['123456789','12.345.678-9'], ['12.345.678-k','12.345.678-K'],
        ['123456789012345','12.345.678-9'], ['123456-7','123.456-7'],
        ['María Katherine del Carmen Pérez González','María Katherine del Carmen Pérez González'],
        ['Nombre largo sin recortar '.repeat(5),'Nombre largo sin recortar '.repeat(5)]]) {
        const valor = await conexion.evaluar(`(()=>{const c=document.getElementById('buscarTrabajadorTexto');c.value=${JSON.stringify(entrada)};c.dispatchEvent(new Event('input'));return c.value;})()`);
        assert.strictEqual(valor, esperado, 'Formato solo para RUT y límite de nueve caracteres sin puntos');
    }
    assert.ok(await conexion.evaluar('!document.getElementById("buscarTrabajadorTexto").hasAttribute("maxlength")'));
    assert.ok(await conexion.evaluar('Array.from(document.getElementById("id_trabajador").options).every(o=>!/[0-9]{1,2}\\.[0-9]{3}\\.[0-9]{3}-[0-9K]/i.test(o.textContent))'));
    assert.ok(await conexion.evaluar('!document.getElementById("imagenQR") && !document.getElementById("textoQR") && !document.getElementById("alternativasQR")'));
    assert.ok((await consultar('Persona inexistente')).includes('No encontramos'));
    // Reproducir la actualización inicial sin sustituir la respuesta real de Django.
    await conexion.evaluar(`window.__buscarOriginal=AgroJornada.buscar;AgroJornada.buscar=async(...args)=>{const resultado=await window.__buscarOriginal(...args);document.dispatchEvent(new CustomEvent('catalogo-offline',{detail:[]}));return resultado;};`);
    await buscarYSeleccionarTrabajador('22.222.222-2');
    await conexion.evaluar('AgroJornada.buscar=window.__buscarOriginal;delete window.__buscarOriginal');
    assert.strictEqual(await conexion.evaluar('document.getElementById("nombreTrabajadorEntrega").textContent'),'Trabajador de demostración');
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(()=>fallosOffline.acuses.length===1,'entrega manual online confirmada por Django');
    await esperar(async()=>(await datosLocales('pendientes')).length===0,'sin pendiente tras confirmación');
    await red(true);
    await buscarYSeleccionarTrabajador('66666666-6');
    assert.strictEqual(await conexion.evaluar('document.getElementById("nombreTrabajadorEntrega").textContent'),'Integrante 1');
    assert.strictEqual(await conexion.evaluar('document.getElementById("botonRegistrarCosecha").textContent'),'Registrar 1 capacho');
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(async()=>(await datosLocales('pendientes')).length===1,'aporte encontrado por RUT guardado offline');
    await buscarYSeleccionarTrabajador('Integrante 2');
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(async()=>(await datosLocales('pendientes')).length===2,'otro integrante inmediato sin bloquear');
    const pendientes = await datosLocales('pendientes'), catalogo = (await datosLocales('jornadas'))[0];
    const ids = pendientes.map(p=>p.uuid).sort();
    assert.ok(!JSON.stringify(catalogo).includes('66666666-6') && catalogo.jornada.busqueda_sal);
    const fueraDeAlcance = JSON.parse(JSON.stringify(catalogo));
    const qrAjeno = '9f52dcf7-522f-4d4a-a330-270b4d623710';
    fueraDeAlcance.jornada.trabajadores.push({...fueraDeAlcance.jornada.trabajadores[0], qr:qrAjeno,
        nombre:'Juan ficticio no autorizado', cuartel_id:99999, cuadrilla:null});
    await guardarCatalogo(fueraDeAlcance); await ir('/planillera/');
    assert.ok((await consultar('Juan ficticio')).includes('No está en tu jornada'));
    assert.ok(await conexion.evaluar(`AgroJornada.identificar(${JSON.stringify(qrAjeno)}).then(()=>false,e=>e.message.includes('no está autorizado'))`));
    await conexion.evaluar(`(()=>{const s=document.getElementById('id_trabajador');s.add(new Option('Intento no autorizado',${JSON.stringify(qrAjeno)}));s.value=${JSON.stringify(qrAjeno)};s.dispatchEvent(new Event('change'));document.getElementById('id_cantidad').value='1';document.getElementById('formRegistroCosecha').requestSubmit();})()`);
    await esperar(()=>conexion.evaluar('!document.getElementById("errorRegistroCosecha").hidden && document.getElementById("explicacionRegistroCosecha").textContent.includes("no está autorizado")'),'validación local antes de guardar una entrega fuera de alcance');
    assert.deepStrictEqual((await datosLocales('pendientes')).map(p=>p.uuid).sort(),ids);
    const sinAlcance = JSON.parse(JSON.stringify(catalogo));
    delete sinAlcance.jornada.regla_autorizacion; delete sinAlcance.jornada.cuarteles_autorizados;
    await guardarCatalogo(sinAlcance); await ir('/planillera/');
    assert.ok((await consultar('Integrante')).includes('Actualiza las autorizaciones'));
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_trabajador").options.length'),1);
    assert.deepStrictEqual((await datosLocales('pendientes')).map(p=>p.uuid).sort(),ids);
    await guardarCatalogo(catalogo); await ir('/planillera/');
    await ir('/planillera/');
    await esperar(()=>conexion.evaluar('document.getElementById("contadorPendientes").textContent==="2"'),'reapertura conserva los dos UUID');
    await buscarYSeleccionarTrabajador('Integrante 1');
    await esperar(()=>conexion.evaluar('document.getElementById("cuentaEntrega").textContent.includes("Podrás registrar")'),'cooldown después de búsqueda y reapertura');
    const antiguo = JSON.parse(JSON.stringify(catalogo));
    delete antiguo.jornada.busqueda_sal;
    antiguo.jornada.trabajadores.forEach(t=>delete t.rut_busqueda);
    await guardarCatalogo(antiguo); await ir('/planillera/');
    assert.ok((await consultar('66666666-6')).includes('Actualiza los datos'));
    await buscarYSeleccionarTrabajador('Integrante 2');
    const vencido = JSON.parse(JSON.stringify(catalogo)); vencido.jornada.hasta='2000-01-01T00:00:00Z';
    await guardarCatalogo(vencido); await ir('/planillera/');
    assert.ok((await consultar('Integrante')).includes('venció'));
    assert.deepStrictEqual((await datosLocales('pendientes')).map(p=>p.uuid).sort(),ids);
    await guardarCatalogo(catalogo); await ir('/planillera/');
    await red(false);
    await esperar(async()=>(await datosLocales('pendientes')).length===0 && fallosOffline.acuses.length===3,'sincronización con UUID originales',60000);
    assert.ok(ids.every(id=>fallosOffline.acuses.some(a=>a.confirmado===id && a.creado)));
    assert.strictEqual(new Set(fallosOffline.acuses.map(a=>a.confirmado)).size,3);
    for (const tema of ['light','dark']) {
        await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)};document.getElementById('registroManualCosecha').open=true;`);
        for (const ancho of [320,390,768,1440]) { await tamano(ancho); await sinDesbordamiento('búsqueda '+tema+' '+ancho); }
    }
    console.log('OK búsqueda real Django: formato y límite solo para RUT, nombres intactos, alcance por cuartel/cuadrilla antes de buscar y capturar, catálogo antiguo/vencido, pendientes y UUID conservados, sincronización y 320/390/768/1440 px en claro/oscuro.');
}

async function probarOffline() {
    const pendientes = () => conexion.evaluar(`new Promise((resolve,reject)=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const t=r.result.transaction('pendientes');const q=t.objectStore('pendientes').getAll();q.onsuccess=()=>resolve(q.result);q.onerror=reject;};r.onerror=reject;})`);
    const red = async offline => {
        // CDP afecta a la pestaña; cortar también la red del proceso del worker.
        fallosOffline.sinRed = offline;
        await conexion.enviar('Network.emulateNetworkConditions', {offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1});
        await esperar(() => conexion.evaluar(`navigator.onLine === ${!offline}`), 'cambio real de conectividad');
    };
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Pendientes:")'), 'inicio de cola');
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Jornada preparada")'), 'preparación automática tras login', 60000);
    const catalogo = await conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const q=r.result.transaction('jornadas').objectStore('jornadas').getAll();q.onsuccess=()=>resolve(q.result[0]);};})`);
    assert.ok(await conexion.evaluar('document.getElementById("avisoJornada").classList.contains("text-bg-success") && document.getElementById("textoAvisoJornada").textContent === "Jornada preparada."'), 'Confirmación sencilla de preparación automática');
    fallosOffline.errorPreparacion = true;
    await conexion.evaluar('document.getElementById("prepararJornada").click()');
    await esperar(() => conexion.evaluar('document.getElementById("avisoJornada").classList.contains("text-bg-danger") && document.getElementById("textoAvisoJornada").textContent.includes("No se pudo conectar con el servidor")'), 'Aviso sencillo si falla preparar');
    fallosOffline.errorPreparacion = false;
    const conservado = await conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const q=r.result.transaction('jornadas').objectStore('jornadas').getAll();q.onsuccess=()=>resolve(q.result[0]);};})`);
    assert.deepStrictEqual(conservado, catalogo, 'Una renovación fallida conserva la jornada descargada');
    const qr = catalogo.jornada.trabajadores[0].qr;
    assert.ok(!JSON.stringify(catalogo).includes('22222222-2'));
    const cache = await conexion.evaluar(`(async()=>{const n=(await caches.keys()).filter(n=>/^agrokodit-publica-v\d+$/.test(n)).sort((a,b)=>Number(a.split('-v').pop())-Number(b.split('-v').pop())).at(-1);if(!n)throw Error('No hay cach? p?blico preparado');const c=await caches.open(n);return (await c.keys()).map(r=>r.url);})()`);
    assert.ok(cache.some(u => u.endsWith('/pwa/entregas/')));
    assert.ok(cache.every(u => u.includes('/static/') || u.includes('cdn.jsdelivr.net/') || u.endsWith('/pwa/entregas/')));
    await red(true);
    await buscarYSeleccionarTrabajador('22222222-2');
    await esperar(() => conexion.evaluar('document.getElementById("id_cantidad").value === "1"'), 'QR local offline');
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(async () => (await pendientes()).length === 1, 'guardado durable sin internet');
    const primero = (await pendientes())[0];
    await conexion.evaluar(`document.getElementById('id_trabajador').value=${JSON.stringify(qr)};document.getElementById('id_trabajador').dispatchEvent(new Event('change'));document.getElementById('formRegistroCosecha').requestSubmit();`);
    await pausa(5100);
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(() => conexion.evaluar('document.getElementById("mensajeOffline").textContent.includes("Espera ")'), 'bloqueo local de doble escaneo');
    assert.strictEqual((await pendientes()).length, 1);
    const anterior = conexion;
    const nueva = await anterior.enviar('Target.createTarget', {url: 'about:blank'});
    const lista = await (await fetch('http://127.0.0.1:' + depuracion + '/json/list')).json();
    const vieja = lista.find(p => p.webSocketDebuggerUrl === anterior.ws.url);
    conexion = new CDP(lista.find(p => p.id === nueva.targetId).webSocketDebuggerUrl);
    await conexion.enviar('Page.enable'); await conexion.enviar('Network.enable'); await red(true);
    if (vieja) await conexion.enviar('Target.closeTarget', {targetId: vieja.id});
    anterior.ws.close(); await conexion.enviar('Page.bringToFront');
    await ir('/planillera/');
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Pendientes: 1")'), 'reapertura de PWA offline');
    assert.deepStrictEqual((await pendientes())[0], primero);
    assert.ok(await conexion.evaluar('document.querySelector("[name=csrfmiddlewaretoken]") === null && document.getElementById("id_trabajador").options.length > 1'));
    const cambiarCaducidad = hasta => conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const tx=r.result.transaction('jornadas','readwrite'),s=tx.objectStore('jornadas'),q=s.getAll();q.onsuccess=()=>{const p=q.result[0];p.jornada.hasta=${JSON.stringify(hasta)};s.put(p);};tx.oncomplete=()=>resolve(true);};})`);
    await cambiarCaducidad(new Date(Date.now() - 1000).toISOString()); await ir('/planillera/');
    await esperar(() => conexion.evaluar('document.getElementById("preparacionVisible").textContent === "Sin preparar" && document.getElementById("estadoJornada").textContent.includes("Actualiza los datos y autorizaciones con conexión")'), 'caducidad local');
    assert.strictEqual((await pendientes()).length, 1);
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_trabajador").options.length'), 1);
    await cambiarCaducidad(catalogo.jornada.hasta); await ir('/planillera/');
    await esperar(() => conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Pendientes: 1")'), 'pendiente conservado tras caducidad');
    fallosOffline.modo = 'sesion'; await red(false);
    try {
        await esperar(() => conexion.evaluar('document.getElementById("mensajeOffline").textContent.includes("Sesión expirada")'), 'sesión expirada conserva cola');
    } catch (error) {
        console.error(await conexion.evaluar('({mensaje:document.getElementById("mensajeOffline").textContent,estado:document.getElementById("estadoJornada").textContent})'));
        throw error;
    }
    assert.strictEqual((await pendientes()).length, 1);
    fallosOffline.modo = 'error';
    await conexion.evaluar('document.getElementById("sincronizarEntregas").click()');
    await esperar(() => conexion.evaluar('document.getElementById("mensajeOffline").textContent.includes("Error temporal")'), 'fallo 503 conserva cola');
    assert.strictEqual((await pendientes()).length, 1);
    fallosOffline.modo = 'conflicto';
    await conexion.evaluar('document.getElementById("sincronizarEntregas").click()');
    await esperar(() => conexion.evaluar('document.getElementById("diagnosticosPendientes").textContent.includes("tarifa actual: $700")'), 'conflicto conservado para soporte');
    assert.strictEqual((await pendientes()).length, 1);
    fallosOffline.modo = 'acuse';
    await conexion.evaluar('document.getElementById("sincronizarEntregas").click()');
    await esperar(() => conexion.evaluar('document.getElementById("mensajeOffline").textContent.includes("Acuse perdido")'), 'respuesta perdida después de guardar');
    assert.strictEqual((await pendientes()).length, 1);
    await conexion.evaluar('document.getElementById("sincronizarEntregas").click()');
    await esperar(async () => (await pendientes()).length === 0, 'reintento confirma UUID sin duplicar');
    assert.strictEqual(fallosOffline.acuses.length, 2);
    assert.strictEqual(fallosOffline.acuses[0].creado, true);
    assert.strictEqual(fallosOffline.acuses[1].creado, false);
    assert.strictEqual(fallosOffline.acuses[1].confirmado, primero.uuid);
    console.log('OK offline: preparación al login, QR local, CAPACHO=1, cooldown, pérdida de red, cierre/reapertura, caducidad, sesión vencida, 503, conflicto, acuse perdido y reintento sin duplicados.');
}

async function probarNavegacionCompartida() {
    const tecla = async (key, code, numero) => {
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key,code,windowsVirtualKeyCode:numero,...(key==='Enter'?{text:'\r'}:{})});
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key,code,windowsVirtualKeyCode:numero});
    };
    const visible = selector => conexion.evaluar(`Array.from(document.querySelectorAll(${JSON.stringify(selector)})).some(e=>e.getBoundingClientRect().width>0 && getComputedStyle(e).visibility!=='hidden')`);
    let estados = 0;
    for (const [rol, cuenta, etiqueta, destinos] of [
        ['jefe','12121212-9','Secciones del jefe de cuadrilla',['/jefe-cuadrilla/?seccion=resumen','/jefe-cuadrilla/?seccion=integrantes','/jefe-cuadrilla/?seccion=registros']],
        ['rrhh','15151515-0','Secciones de Recursos Humanos',['/recursos-humanos/','/invitaciones/']],
        ['planillera','11111111-1','Secciones de planillera',['/planillera/','/planillera/?pestana=cuadrillas']],
        ['temporero','22222222-2','Secciones del temporero',['/','/mi-qr/','/historial/']],
        ['administrador','88888888-8',null,[]],
    ]) {
        await entrar(cuenta); await ir('/mi-perfil/');
        for (const ancho of [320,768,1440]) for (const tema of ['light','dark']) {
            await tamano(ancho);
            await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
            await sinDesbordamiento('navegación propia '+rol+ancho+tema);
            if (etiqueta) {
                const selector='.secciones-navbar[aria-label='+JSON.stringify(etiqueta)+']';
                assert.deepStrictEqual(await conexion.evaluar(`Array.from(document.querySelectorAll(${JSON.stringify(selector+' a')})).map(e=>e.getAttribute('href'))`),destinos);
                assert.strictEqual(await visible(selector),ancho>=992,'Navegación principal por tamaño '+rol);
            } else assert.ok(await conexion.evaluar('!!document.querySelector(".sidebar-animada")'));
            const boton=ancho<992?'.navegacion-movil .boton-configuracion':rol==='administrador'?'.tema-escritorio .boton-configuracion':'.navbar.d-none.d-lg-flex .boton-configuracion';
            // Activación y cierre con teclado; esperar eventos, no una pausa arbitraria.
            await conexion.evaluar(`window.__opcionesAbiertas=false;document.getElementById('menuCuenta').addEventListener('shown.bs.offcanvas',()=>window.__opcionesAbiertas=true,{once:true});document.querySelector(${JSON.stringify(boton)}).focus()`);
            await conexion.enviar('Page.bringToFront');
            assert.ok(await conexion.evaluar(`document.visibilityState==='visible' && document.activeElement===document.querySelector(${JSON.stringify(boton)})`),'Botón enfocado en pestaña visible');
            await tecla('Enter','Enter',13);
            try {
                await esperar(()=>conexion.evaluar('window.__opcionesAbiertas'),'opciones mostradas '+rol+ancho+tema);
            } catch(error) {
                console.log('Opciones: '+JSON.stringify(await conexion.evaluar('({visible:document.visibilityState,activo:document.activeElement.tagName,id:document.activeElement.id,clase:document.getElementById("menuCuenta").className})')));
                await captura('navegacion-fallo'); throw error;
            }
            assert.ok(await visible('#menuCuenta a[href="/mi-perfil/"]'));
            if (rol==='jefe' || rol==='rrhh') {
                assert.strictEqual(await visible('#menuCuenta nav'),ancho<992,'Accesos operativos solo móviles '+rol);
                assert.deepStrictEqual(await conexion.evaluar('Array.from(document.querySelectorAll("#menuCuenta nav a")).map(e=>e.getAttribute("href"))'),destinos);
            }
            if (rol==='planillera') assert.strictEqual(await visible('#menuCuenta a[href="/planillera/"]'),ancho<992);
            if (ancho!==768) await captura('navegacion-'+rol+'-'+ancho+'-'+tema);
            await tecla('Escape','Escape',27);
            await esperar(()=>conexion.evaluar('!document.getElementById("menuCuenta").classList.contains("show") && !document.querySelector(".offcanvas-backdrop")'),'opciones cerradas');
            assert.ok(await conexion.evaluar(`document.activeElement===document.querySelector(${JSON.stringify(boton)})`),'Foco devuelto a opciones');
            if (ancho!==768 && (rol==='jefe' || rol==='rrhh')) await captura('perfil-navegacion-'+rol+'-'+ancho+'-'+tema);
            estados++;
        }
        // Desde la pantalla compartida, un enlace operativo debe cambiar de ruta.
        if (rol==='jefe' || rol==='rrhh' || rol==='planillera') {
            const destino=destinos.at(-1);
            for (const ancho of [1440,390]) {
                await tamano(ancho); await conexion.enviar('Page.bringToFront');
                let selector='.secciones-navbar';
                if (ancho<992) {
                    selector=rol==='planillera'?'.navegacion-inferior':'#menuCuenta nav';
                    if (rol!=='planillera') await conexion.evaluar(`new Promise(resolve=>{const menu=document.getElementById('menuCuenta');menu.addEventListener('shown.bs.offcanvas',resolve,{once:true});document.querySelector('.navegacion-movil .boton-configuracion').click()})`);
                }
                await conexion.evaluar(`document.querySelector(${JSON.stringify(selector+' a[href="'+destino+'"]')}).click()`);
                await esperar(()=>conexion.evaluar(`location.pathname===${JSON.stringify(new URL(destino,origen).pathname)} && document.readyState==='complete' && !!document.getElementById('contenidoAplicacion')`),'destino operativo '+rol);
                if (rol==='jefe') assert.ok(await conexion.evaluar('Array.from(document.querySelectorAll("[data-panel]:not([hidden])")).every(e=>e.dataset.panel==="registros")'));
                if (rol==='planillera') assert.ok(await conexion.evaluar('document.getElementById("cuadrillas-tab").classList.contains("active")'));
                await ir('/mi-perfil/');
            }
        }
        // Política completa: ida y vuelta reales, con el mismo rol y sin POST.
        await conexion.evaluar('document.querySelector(\'a[href^="/privacidad/"]\').click()');
        await esperar(()=>conexion.evaluar('location.pathname==="/privacidad/" && !!document.getElementById("volverPrivacidad")'),'política con retorno');
        assert.strictEqual(await conexion.evaluar('document.getElementById("volverPrivacidad").getAttribute("href")'),'/mi-perfil/');
        if (rol==='jefe') for (const ancho of [320,1440]) for (const tema of ['light','dark']) {
            await tamano(ancho);
            await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
            assert.ok(await visible('#volverPrivacidad'));
            await sinDesbordamiento('política '+ancho+tema);
            await captura('privacidad-retorno-'+ancho+'-'+tema);
        }
        await conexion.evaluar('document.getElementById("volverPrivacidad").focus()');
        await tecla('Enter','Enter',13);
        await esperar(()=>conexion.evaluar('location.pathname==="/mi-perfil/" && !!document.getElementById("formMiPerfil")'),'retorno a perfil');
    }
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    await tamano(390); await sinDesbordamiento('movimiento reducido');
    console.log('OK navegación compartida: '+estados+' estados (5 roles, 320/768/1440, ambos temas), enlaces operativos, menú sin duplicados en escritorio, Enter/Escape/foco, política y retorno. Solo SQLite ficticia. Capturas: '+carpeta);
}

async function probarTextoAdministrador() {
    assert.strictEqual(origen,origenFicticio,'Solo datos ficticios');
    const antes=process.argv.includes('--antes-texto-admin'), resultados=[];
    const referencia=process.argv.find(a=>a.startsWith('--referencia-texto='));
    const originales=antes?null:JSON.parse(fs.readFileSync(referencia.split('=').slice(1).join('='),'utf8'));
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    for(const [rol,cuenta,rutas] of [['admin','88888888-8',['/trabajadores/','/','/predios/','/huertos/','/cuarteles/','/cuadrillas/']],
        ['rrhh','15151515-0',['/recursos-humanos/']],['jefe','12121212-9',['/jefe-cuadrilla/']],
        ['planillera','11111111-1',['/planillera/']],['temporero','22222222-2',['/']]]){
        if(process.argv.includes('--medir-composicion-admin')&&rol==='admin')rutas.push('/invitaciones/','/mi-perfil/');
        await entrar(cuenta);
        for(const ancho of [390,1440]) for(const tema of ['light','dark']) for(const ruta of rutas){
            await tamano(ancho);await ir(ruta);await conexion.enviar('Page.bringToFront');
            await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
            await conexion.evaluar('scrollTo(0,0)');
            await sinDesbordamiento('texto '+rol+' '+tema+' '+ancho);
            const datos=await conexion.evaluar(`(()=>{
                const estilo=e=>{if(!e)return null;const s=getComputedStyle(e);let opacidad=1;for(let n=e;n;n=n.parentElement)opacidad*=Number(getComputedStyle(n).opacity);return {color:s.color,peso:s.fontWeight,opacidad,tamano:s.fontSize}};
                const card=document.querySelector('.personal-tarjeta')||document.querySelector('#contenidoAplicacion .card');
                const s=e=>e&&getComputedStyle(e);
                return {principal:estilo(card?.querySelector('.card-text')),etiqueta:estilo(card?.querySelector('.card-text strong')),
                    nombre:estilo(card?.querySelector('.card-title')),ayuda:estilo(Array.from(document.querySelectorAll('.gestion-nota,.text-muted')).find(e=>e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))),
                    titulo:estilo(document.querySelector('#contenidoAplicacion h2.text-success')),
                    icono:estilo(card?.querySelector('i.text-success')),fondo:s(document.body).backgroundColor,
                    tarjeta:s(card)?.backgroundColor,barra:s(document.querySelector('.sidebar-animada'))?.backgroundColor};
            })()`);
            const composicion=process.argv.includes('--medir-composicion-admin')?await conexion.evaluar(`(()=>{
                const rect=e=>e?e.getBoundingClientRect():null;
                const pagina=document.querySelector('#contenidoAplicacion > .gestion-pagina,#contenidoAplicacion > .perfil-cuenta');
                const aviso=rect(document.getElementById('avisoUsoDatos'));
                const encabezado=rect(pagina?.querySelector(':scope > .gestion-encabezado,:scope > .d-flex:first-of-type,:scope > header'));
                const descripcion=rect(pagina?.querySelector(':scope > .gestion-nota'));
                const filtros=rect(document.getElementById('filtrosPersonal'));
                const resultados=rect(pagina?.querySelector('#listaPersonal,:scope > .row,:scope > .alert-info'));
                const barra=document.querySelector('.sidebar-animada'),contenido=document.getElementById('contenidoAplicacion');
                return {avisoEncabezado:aviso&&encabezado?encabezado.top-aviso.bottom:null,
                    descripcionFiltros:descripcion&&filtros?filtros.top-descripcion.bottom:null,
                    encabezadoResultados:encabezado&&resultados?resultados.top-encabezado.bottom:null,
                    anchoBarra:barra?getComputedStyle(barra).width:null,transicionBarra:barra?getComputedStyle(barra).transition:null,
                    margenContenido:getComputedStyle(contenido).marginLeft,anchoContenido:contenido.getBoundingClientRect().width};
            })()`):null;
            if(!antes){
                const original=originales.find(x=>x.rol===rol&&x.ancho===ancho&&x.tema===tema&&x.ruta===ruta);
                assert.ok(original,'Misma muestra de referencia');
                if(composicion){
                    for(const clave of ['anchoBarra','transicionBarra','margenContenido'])assert.strictEqual(composicion[clave],original.composicion[clave],clave+' intacto');
                    if(rol!=='admin')assert.deepStrictEqual(composicion,original.composicion,'Composicion de otros roles intacta');
                    else if(ruta!=='/mi-perfil/')assert.ok(composicion.avisoEncabezado>=16&&composicion.avisoEncabezado<=40,'Separacion comoda aviso/encabezado: '+JSON.stringify(composicion));
                }
                if(rol==='admin'&&tema==='light'){
                    if(datos.principal){assert.strictEqual(datos.principal.color,'rgb(32, 45, 39)');assert.strictEqual(datos.principal.opacidad,1);}
                    if(datos.etiqueta){assert.strictEqual(datos.etiqueta.color,'rgb(32, 45, 39)');assert.strictEqual(datos.etiqueta.peso,'600');}
                    if(ruta==='/trabajadores/'){assert.strictEqual(datos.nombre.color,'rgb(32, 45, 39)');assert.strictEqual(datos.nombre.peso,'700');}
                    if(datos.ayuda){assert.strictEqual(datos.ayuda.color,'rgb(82, 97, 89)');assert.strictEqual(datos.ayuda.opacidad,1);}
                    for(const clave of ['titulo','icono','fondo','tarjeta','barra'])assert.deepStrictEqual(datos[clave],original.datos[clave],clave+' conservado');
                }else assert.deepStrictEqual(datos,original.datos,'Otro rol o tema oscuro intacto');
                if(rol==='admin'&&ruta==='/'){
                    const tarifa=await conexion.evaluar(`(()=>{const a=document.querySelector('.tarifa-etiqueta'),v=a.nextElementSibling;return [getComputedStyle(a).color,getComputedStyle(a).fontWeight,getComputedStyle(v).color]})()`);
                    assert.deepStrictEqual(tarifa,tema==='light'?['rgb(32, 45, 39)','600','rgb(32, 45, 39)']:['rgb(184, 201, 181)','400','rgb(239, 245, 235)']);
                }
                if(ruta==='/trabajadores/'||rol==='rrhh'){
                    await conexion.evaluar(`(()=>{const m=document.getElementById('modalDetallePersonal');m.dataset.ensayoTexto='abriendo';m.addEventListener('shown.bs.modal',()=>m.dataset.ensayoTexto='abierto',{once:true});document.querySelector('[data-detalle-personal]').click()})()`);
                    await esperar(()=>conexion.evaluar(`document.getElementById('modalDetallePersonal').dataset.ensayoTexto==='abierto'&&!document.querySelector('[data-personal-contenido]').hidden`),'detalle cargado y visible');
                    const modal=await conexion.evaluar(`(()=>{const m=document.getElementById('modalDetallePersonal'),d=getComputedStyle(m.querySelector('dt')),t=getComputedStyle(m.querySelector('.modal-title'));return [d.color,d.fontWeight,t.color]})()`);
                    assert.deepStrictEqual(modal,tema==='dark'?['rgb(184, 201, 181)','500','rgb(183, 210, 170)']:rol==='admin'?['rgb(32, 45, 39)','600','rgb(32, 45, 39)']:['rgb(82, 97, 89)','500','rgb(23, 99, 68)']);
                    await conexion.evaluar(`(()=>{const m=document.getElementById('modalDetallePersonal');m.addEventListener('hidden.bs.modal',()=>m.dataset.ensayoTexto='cerrado',{once:true});m.querySelector('.btn-close').click()})()`);
                    await esperar(()=>conexion.evaluar(`document.getElementById('modalDetallePersonal').dataset.ensayoTexto==='cerrado'`),'detalle cerrado');
                }
            }
            resultados.push({rol,ancho,tema,ruta,datos,composicion});
            if(ruta==='/trabajadores/'||(rol==='rrhh'&&tema==='light')){await conexion.evaluar('scrollTo(0,0)');await captura('texto-'+rol+'-'+ancho+'-'+tema);}
        }
    }
    fs.writeFileSync(path.join(carpeta,'texto-admin.json'),JSON.stringify(resultados,null,2));
    console.log((antes?'REFERENCIA':'OK')+' texto Administrador: '+resultados.length+' estados; datos ficticios. Capturas y estilos: '+carpeta);
}

async function probarTemaNeutro() {
    const antes=process.argv.includes('--capturar-tema-antes'), resultados=[];
    const contraste=(a,b)=>{
        const luz=c=>(c.trim().startsWith('#')?c.trim().slice(1).match(/../g).map(v=>parseInt(v,16)):c.match(/[\d.]+/g).slice(0,3).map(Number)).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;}).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
        const x=luz(a),y=luz(b);return(Math.max(x,y)+.05)/(Math.min(x,y)+.05);
    };
    async function revisar(pantalla, ancho, tema) {
        await conexion.enviar('Page.bringToFront');
        await esperar(()=>conexion.evaluar('document.visibilityState==="visible"'),'pestaña visual visible');
        await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
        await sinDesbordamiento(pantalla+' '+ancho+' '+tema);
        await esperar(async()=>{
            await conexion.enviar('Page.bringToFront');
            return conexion.evaluar(`document.getAnimations().filter(a=>a instanceof CSSTransition).every(a=>{const e=a.effect.target,r=e.getBoundingClientRect();return getComputedStyle(e).visibility==='hidden'||r.width===0||r.bottom<=0||r.top>=innerHeight||a.playState==='finished'})`);
        },'transiciones visibles terminadas');
        const datos=await conexion.evaluar(`(()=>{
            const s=e=>e&&getComputedStyle(e),card=document.querySelector('main .card,#contenidoAplicacion .card,.login-ui .card')||document.querySelector('main');
            const nav=document.querySelector('.navegacion-movil,.navbar.d-lg-flex'),primario=document.querySelector('.btn-success,.btn-primary');
            const nota=document.getElementById('avisoUsoDatos'),control=document.querySelector('input.form-control:not([type=hidden]),select.form-select');
            return {fondo:s(document.body).backgroundColor,texto:s(document.body).color,
                tarjeta:s(card)?.backgroundColor,secundario:getComputedStyle(document.documentElement).getPropertyValue('--app-secundario'),
                nav:s(nav)?.backgroundColor,boton:primario?[s(primario).color,s(primario).backgroundColor]:null,
                control:control?[s(control).borderTopColor,s(control).backgroundColor]:null,
                alturaAviso:nota?.getBoundingClientRect().height||0,
                perfilColumnas:document.querySelector('.perfil-campos')?s(document.querySelector('.perfil-campos')).gridTemplateColumns.split(' ').length:null};
        })()`);
        if(!antes){
            const publica=['login','privacidad','registro'].includes(pantalla);
            assert.strictEqual(datos.fondo,tema==='light'?'rgb(243, 245, 244)':publica?'rgb(28, 48, 37)':'rgb(17, 35, 27)','Fondo '+pantalla);
            assert.ok(contraste(datos.texto,datos.fondo)>=4.5,'Texto principal '+pantalla);
            if(datos.tarjeta && datos.tarjeta!=='rgba(0, 0, 0, 0)'){
                assert.strictEqual(datos.tarjeta,tema==='light'?'rgb(255, 255, 255)':'rgb(28, 48, 37)','Superficie '+pantalla);
                assert.ok(contraste(datos.secundario,datos.tarjeta)>=4.5,'Texto secundario '+pantalla);
            }
            if(datos.nav) assert.strictEqual(datos.nav,tema==='light'?'rgb(23, 61, 48)':'rgb(16, 43, 29)','Navegación '+pantalla);
            if(datos.boton) assert.ok(contraste(...datos.boton)>=4.5,'Acción legible '+pantalla+' '+ancho+' '+tema+' '+JSON.stringify(datos.boton));
            if(datos.control && tema==='light') assert.ok(contraste(...datos.control)>=3,'Borde de control '+pantalla);
            if(datos.perfilColumnas) assert.strictEqual(datos.perfilColumnas,ancho>=768?2:1,'Campos adaptables');
            if(datos.alturaAviso && ancho>=1024) assert.ok(datos.alturaAviso<155,'Aviso compacto en escritorio');
        }
        resultados.push({pantalla,ancho,tema,...datos});
        if(ancho===390 || ancho===1440) await captura('tema-'+pantalla+'-'+ancho+'-'+tema);
    }
    for(const [rol,cuenta,ruta] of [['planillera','11111111-1','/planillera/'],['administrador','88888888-8','/'],
        ['rrhh','15151515-0','/recursos-humanos/'],['jefe','12121212-9','/jefe-cuadrilla/'],['temporero','22222222-2','/']]){
        await entrar(cuenta);
        for(const ancho of [320,390,1024,1440]) for(const tema of ['light','dark']){
            await tamano(ancho);await ir(ruta);await revisar(rol,ancho,tema);
            await ir('/mi-perfil/');await revisar('perfil-'+rol,ancho,tema);
            if(!antes){
                await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
                await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
                await conexion.evaluar('document.getElementById("id_email").focus()');
                const foco=await conexion.evaluar('(()=>{const s=getComputedStyle(document.getElementById("id_email"));return {ancho:parseFloat(s.outlineWidth),color:s.outlineColor,fondo:s.backgroundColor}})()');
                assert.ok(foco.ancho>=3 && contraste(foco.color,foco.fondo)>=3,'Foco visible de formulario');
            }
            if(rol==='temporero' && (ancho===390||ancho===1440)){
                await ir('/mi-qr/');await esperar(()=>conexion.evaluar('!!document.querySelector("#miCodigoQR svg")'),'QR ficticio');
                assert.strictEqual(await conexion.evaluar('getComputedStyle(document.getElementById("miCodigoQR")).backgroundColor'),'rgb(255, 255, 255)');
                await revisar('qr',ancho,tema);await ir('/historial/');await revisar('historial',ancho,tema);
                assert.strictEqual(await conexion.evaluar('document.querySelectorAll("a.historial-barra").length'),7,'Siete días seleccionables');
            }
        }
    }
    await conexion.enviar('Network.clearBrowserCookies');
    for(const ancho of [390,1440]) for(const tema of ['light','dark']){
        await tamano(ancho);await ir('/accounts/login/');await revisar('login',ancho,tema);
        for(const ruta of ['/privacidad/','/registrarse/']){
            await conexion.enviar('Page.navigate',{url:origen+ruta});
            await esperar(()=>conexion.evaluar(`location.pathname===${JSON.stringify(ruta)} && document.readyState==='complete' && !!document.querySelector('main')`),'pública '+ruta);
            await revisar(ruta==='/privacidad/'?'privacidad':'registro',ancho,tema);
        }
    }
    fs.writeFileSync(path.join(carpeta,'tema-resultados.json'),JSON.stringify(resultados,null,2));
    console.log((antes?'REFERENCIA VISUAL':'OK tema neutro')+': '+resultados.length+' estados, cinco roles y públicas, claro/oscuro, 320/390/1024/1440, perfil, aviso, QR y gráfico. Solo SQLite ficticia. Capturas: '+carpeta);
}

async function probarMiPerfil() {
    let comprobaciones = 0;
    const contraste = (a, b) => {
        const luz = color => { const v = color.match(/[\d.]+/g).slice(0,3).map(Number).map(n => {
            n /= 255; return n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4;
        }); return v[0]*.2126 + v[1]*.7152 + v[2]*.0722; };
        const x=luz(a), y=luz(b); return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);
    };
    if (!process.argv.includes('--solo-mi-perfil-barra')) {
    for (const [rol, cuenta] of [['administrador','88888888-8'],['rrhh','15151515-0'],['jefe','12121212-9'],['planillera','11111111-1'],['temporero','22222222-2']]) {
        await entrar(cuenta);
        assert.ok(await conexion.evaluar('!!document.querySelector(\'a[href="/mi-perfil/"]\')'), 'Enlace propio '+rol);
        await ir('/mi-perfil/');
        assert.ok(await conexion.evaluar('!!document.getElementById("formMiPerfil") && !!document.getElementById("avisoUsoDatos")'));
        for (const ancho of [320,390,1440]) {
            await tamano(ancho);
            for (const tema of ['light','dark']) {
                await conexion.evaluar(`document.documentElement.setAttribute('data-bs-theme',${JSON.stringify(tema)})`);
                await sinDesbordamiento('Mi perfil '+rol+ancho+tema);
                const colores=await conexion.evaluar(`(()=>{const tarjeta=getComputedStyle(document.querySelector('main .card')), texto=getComputedStyle(document.querySelector('main .text-muted')); return [tarjeta.color,tarjeta.backgroundColor,texto.color]})()`);
                assert.ok(contraste(colores[0],colores[1])>=4.5 && contraste(colores[2],colores[1])>=4.5);
                if (ancho!==320) await captura('perfil-'+rol+'-'+ancho+'-'+tema);
                comprobaciones++;
            }
        }
    }
    // Datos inválidos conservados tras validación real del servidor, no solo HTML5.
    await conexion.evaluar(`const f=document.getElementById('formMiPerfil'),b=f.querySelector('button[type=submit]');f.noValidate=true;b.formNoValidate=true;f.elements.email.value='invalido';f.elements.telefono.value='12';f.requestSubmit(b)`);
    await esperar(()=>conexion.evaluar('!!document.querySelector("#formMiPerfil [role=alert]")'),'errores Django');
    assert.strictEqual(await conexion.evaluar('document.querySelector("[name=telefono]").value'),'12');
    for (const ancho of [390,1440]) for (const tema of ['light','dark']) {
        await tamano(ancho);
        await conexion.evaluar(`document.documentElement.setAttribute('data-bs-theme',${JSON.stringify(tema)})`);
        const colores=await conexion.evaluar(`(()=>{const error=getComputedStyle(document.querySelector('#formMiPerfil [role=alert]')), tarjeta=getComputedStyle(document.querySelector('main .card'));return[error.color,tarjeta.backgroundColor]})()`);
        assert.ok(contraste(...colores)>=4.5,'Error legible '+tema);
        await captura('perfil-error-'+ancho+'-'+tema);
    }
    // Un fallo de red no confirma ni bloquea el perfil; dos submit producen un intento.
    await conexion.evaluar(`window.fetchReal=window.fetch;window.intentosAviso=0;window.fetch=(...a)=>String(a[0]).includes('/mi-perfil/aviso/')?(window.intentosAviso++,new Promise((_,rechazar)=>{window.rechazarAviso=rechazar})):window.fetchReal(...a);const f=document.getElementById('formAvisoUso');f.requestSubmit();f.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));`);
    assert.strictEqual(await conexion.evaluar('window.intentosAviso'),1);
    assert.ok(await conexion.evaluar('document.querySelector("#formAvisoUso button").disabled'));
    await conexion.evaluar('window.rechazarAviso(new Error("Red ficticia"))');
    await esperar(()=>conexion.evaluar('!document.getElementById("errorAvisoUso").hidden && !document.querySelector("#formAvisoUso button").disabled'),'reintento disponible');
    await captura('aviso-error-oscuro');
    await conexion.evaluar('window.fetch=window.fetchReal;document.getElementById("formAvisoUso").requestSubmit()');
    await esperar(()=>conexion.evaluar('!document.getElementById("avisoUsoDatos")'),'cierre confirmado');
    await ir('/mi-perfil/');
    assert.ok(await conexion.evaluar('!document.getElementById("avisoUsoDatos")'),'No repite versión cerrada');
    // Guardado real ficticio y mensaje de destino, conservando ausencia de aviso.
    await conexion.evaluar(`const f=document.getElementById('formMiPerfil');f.elements.email.value='contacto@example.invalid';f.elements.telefono.value='+56 (9) 1234-5678';f.elements.telefono_emergencia.value='221234567';f.requestSubmit()`);
    await esperar(()=>conexion.evaluar('!!document.querySelector("main [role=status]") && document.querySelector("[name=telefono]").value==="+56912345678"'),'guardado de contactos');
    assert.ok(await conexion.evaluar('!document.getElementById("avisoUsoDatos")'));
    await captura('perfil-guardado');
    }
    // Foco y contraste computados de la barra, estado activo y botón presionado.
    await tamano(1440); await entrar('88888888-8'); await ir('/cuadrillas/');
    for (const tema of ['light','dark']) {
        await conexion.evaluar(`document.documentElement.setAttribute('data-bs-theme',${JSON.stringify(tema)});document.querySelector('.sidebar-animada .activo').focus()`);
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
        await conexion.evaluar("document.querySelector('.sidebar-animada .activo').focus()");
        await conexion.evaluar("Promise.all(document.querySelector('.sidebar-animada').getAnimations({subtree:true}).map(a=>a.finished.catch(()=>{})))");
        const color=await conexion.evaluar(`(()=>{const e=document.querySelector('.sidebar-animada .activo'),s=getComputedStyle(e);return [getComputedStyle(e.querySelector('.nav-texto')).color,s.backgroundColor,s.outlineColor,getComputedStyle(e.querySelector('.nav-icono')).color]})()`);
        assert.ok(contraste(color[0],color[1])>=4.5 && contraste(color[3],color[1])>=3 && contraste(color[2],color[1])>=3,'Texto/icono/foco '+tema+' '+JSON.stringify(color));
        await captura('barra-expandida-'+tema);
        await conexion.evaluar("document.activeElement.blur()");
        await conexion.enviar('Input.dispatchMouseEvent',{type:'mouseMoved',x:900,y:800});
        await esperar(()=>conexion.evaluar("document.querySelector('.sidebar-animada').getBoundingClientRect().width<100"),'barra contraída');
        await captura('barra-contraida-'+tema);
        const boton=await conexion.evaluar(`(()=>{const e=document.querySelector('.btn-success');e.classList.add('active');const s=getComputedStyle(e);return[s.color,s.backgroundColor]})()`);
        assert.ok(contraste(...boton)>=4.5,'Botón presionado '+tema);
    }
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    await ir('/mi-perfil/');
    await conexion.evaluar("document.getElementById('id_email').focus()");
    assert.strictEqual(await conexion.evaluar('document.activeElement.id'),'id_email');
    await conexion.enviar('DOM.enable'); await conexion.enviar('CSS.enable');
    for(const tema of ['light','dark']) {
        await ir('/mi-perfil/');await conexion.enviar('Page.bringToFront');
        await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
        const documento=(await conexion.enviar('DOM.getDocument')).root.nodeId;
        const boton=(await conexion.enviar('DOM.querySelector',{nodeId:documento,selector:'#formMiPerfil button[type=submit]'})).nodeId;
        const colores=()=>conexion.evaluar(`(()=>{const e=document.querySelector('#formMiPerfil button[type=submit]'),s=getComputedStyle(e);return[s.color,s.backgroundColor]})()`);
        const normal=await colores(); assert.ok(contraste(...normal)>=4.5);
        await conexion.enviar('CSS.forcePseudoState',{nodeId:boton,forcedPseudoClasses:['hover']});
        const hover=await colores(); assert.ok(contraste(...hover)>=4.5);
        if(tema==='light') assert.notStrictEqual(hover[1],normal[1],'Hover principal mas oscuro');
        await conexion.enviar('CSS.forcePseudoState',{nodeId:boton,forcedPseudoClasses:['active']});
        assert.ok(contraste(...await colores())>=4.5,'Accion presionada legible');
        await conexion.enviar('CSS.forcePseudoState',{nodeId:boton,forcedPseudoClasses:[]});
        await conexion.evaluar('document.querySelector("#formMiPerfil button[type=submit]").disabled=true');
        assert.ok(await conexion.evaluar('Number(getComputedStyle(document.querySelector("#formMiPerfil button[type=submit]")).opacity)<1'),'Deshabilitado reconocible');
        await conexion.evaluar('document.querySelector("#formMiPerfil button[type=submit]").disabled=false;document.getElementById("id_email").classList.add("is-invalid");document.getElementById("id_email").focus()');
        assert.strictEqual(await conexion.evaluar('getComputedStyle(document.getElementById("id_email")).borderTopColor'),tema==='light'?'rgb(180, 35, 48)':'rgb(234, 134, 143)','Error conserva borde rojo al enfocar');
        await conexion.evaluar('document.getElementById("id_email").classList.remove("is-invalid");document.getElementById("id_email").setAttribute("aria-invalid","true")');
        assert.strictEqual(await conexion.evaluar('getComputedStyle(document.getElementById("id_email")).borderTopColor'),tema==='light'?'rgb(180, 35, 48)':'rgb(234, 134, 143)','Error accesible conserva semantica');
        await conexion.evaluar('document.getElementById("id_email").removeAttribute("aria-invalid")');
    }
    console.log('OK estados: normal, hover, presionado, deshabilitado, foco y error de formulario; ambos temas y movimiento reducido.');
    console.log(process.argv.includes('--solo-mi-perfil-barra')
        ? 'OK barra A2/A: selección, iconos, foco, expandida/contraída, botón presionado y movimiento reducido. Capturas: '+carpeta
        : 'OK Mi perfil: '+comprobaciones+' combinaciones de rol/tamaño/tema; errores reales, conservación de datos, cierre explícito, red/doble envío/reintento, persistencia, foco, contraste y movimiento reducido. Capturas: '+carpeta);
}

async function probarPublicasCandidata() {
    assert.strictEqual(origen, origenFicticio);
    const abrir = async ruta => {
        const marca = 'publica-' + Date.now();
        await conexion.evaluar('window.__publica=' + JSON.stringify(marca));
        await conexion.enviar('Page.navigate', {url: origen+ruta});
        await esperar(()=>conexion.evaluar(`window.__publica!==${JSON.stringify(marca)} && document.readyState==='complete' && !!document.querySelector('main') && location.pathname===${JSON.stringify(ruta)}`),'pantalla pública '+ruta);
    };
    for (const ancho of [390,1440]) for (const tema of ['light','dark']) {
        await tamano(ancho); await ir('/accounts/login/');
        await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
        const enlace = await conexion.evaluar(`Array.from(document.querySelectorAll('a')).find(e=>e.textContent.trim()==='Registrarme')?.getAttribute('href')`);
        assert.ok(enlace);
        await sinDesbordamiento('Login '+ancho+tema); await captura('login-'+ancho+'-'+tema);
        await abrir(enlace);
        await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
        assert.ok(await conexion.evaluar('!document.querySelector("form") && document.body.textContent.includes("registro")'),'Servicio apagado sin formulario aparente');
        await captura('registro-no-disponible-'+ancho+'-'+tema);
        await abrir('/privacidad/');
        await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
        assert.ok(await conexion.evaluar('document.body.textContent.includes("no acredita cumplimiento legal") && document.body.textContent.includes("no operativo")'));
        assert.strictEqual(await conexion.evaluar('document.getElementById("volverPrivacidad").getAttribute("href")'),'/accounts/login/');
        const contrasteRegreso=await conexion.evaluar(`(()=>{const s=getComputedStyle(document.getElementById('volverPrivacidad'));const luz=c=>{const v=c.match(/[\\d.]+/g).slice(0,3).map(n=>{n=Number(n)/255;return n<=.04045?n/12.92:((n+.055)/1.055)**2.4});return v[0]*.2126+v[1]*.7152+v[2]*.0722};const a=luz(s.color),b=luz(s.backgroundColor);return(Math.max(a,b)+.05)/(Math.min(a,b)+.05)})()`);
        assert.ok(contrasteRegreso>=4.5,'Contraste del retorno '+tema);
        await sinDesbordamiento('Política y regreso '+ancho+tema);
        await captura('privacidad-demo-'+ancho+'-'+tema);
    }
    await entrar('22222222-2'); await ir('/mi-perfil/');
    assert.ok(await conexion.evaluar('document.getElementById("avisoUsoDatos").textContent.includes("ficticios")'));
    await captura('perfil-demostracion');
    console.log('OK pantallas públicas: login, Registrarme deshabilitado y política de demostración, móvil/escritorio y ambos temas. Capturas: '+carpeta);
}

async function principal() {
    if(process.argv.includes('--solo-texto-admin')&&['--comprobar-servidor-real','--django-real-cuadrillas','--demo-registro-normal'].some(x=>process.argv.includes(x)))throw new Error('Texto solo admite SQLite ficticia.');
    if (puertoAislado !== 8001 && ['--demo-registro-normal','--django-real-cuadrillas','--comprobar-servidor-real'].some(x=>process.argv.includes(x))) throw new Error('Puerto alternativo solo para SQLite en memoria.');
    if (process.argv.includes('--solo-navegacion-compartida') && ['--comprobar-servidor-real','--django-real-cuadrillas'].some(x=>process.argv.includes(x))) throw new Error('Navegación compartida solo admite SQLite ficticia.');
    if (process.argv.includes('--solo-publicas-candidata') && ['--comprobar-servidor-real', '--django-real-cuadrillas'].some(x => process.argv.includes(x))) throw new Error('Pantallas públicas solo admiten SQLite ficticia.');
    if (process.argv.includes('--solo-mi-perfil') && ['--comprobar-servidor-real', '--django-real-cuadrillas'].some(x => process.argv.includes(x))) throw new Error('Mi perfil solo admite SQLite ficticia.');
    if (process.argv.includes('--demo-registro-normal') && !process.argv.includes('--solo-autorregistro')) {
        throw new Error('La demostración normal solo admite la prueba aislada de autorregistro.');
    }
    if (['--solo-tema-neutro', '--solo-invitaciones', '--solo-autorregistro', '--solo-asignacion-pendiente', '--solo-asignacion-rrhh', '--solo-envios-creacion', '--solo-opciones', '--solo-selectores', '--solo-detalle-personal', '--solo-paginacion-personal', '--solo-detalles', '--solo-ux-operaciones', '--solo-rendimiento', '--solo-historial', '--solo-perfiles', '--solo-arranque', '--solo-arranque-actualizacion'].some(modo => process.argv.includes(modo)) && (process.argv.includes('--comprobar-servidor-real') || process.argv.includes('--django-real-cuadrillas'))) {
        throw new Error('Invitaciones solo se prueba con la demo SQLite aislada. No combinar servidores.');
    }
    if (process.argv.includes('--solo-sesiones') && (process.argv.includes('--comprobar-servidor-real') || process.argv.includes('--django-real-cuadrillas'))) throw new Error('Sesiones solo admite el servidor ficticio aislado.');
    const servidorReal = process.argv.includes('--comprobar-servidor-real');
    if (process.argv.includes('--solo-carcasa-offline') && ['--comprobar-servidor-real', '--django-real-cuadrillas', '--demo-registro-normal'].some(modo => process.argv.includes(modo))) throw new Error('Carcasa offline solo admite WSGI y SQLite ficticios.');
    if (servidorReal) origen = 'http://127.0.0.1:8000';
    if (!servidorReal) {
    // Evitar conectar accidentalmente con otro proceso que ocupe el puerto de la demo.
    await new Promise((resolve, reject) => {
        const puerto = net.createServer(); puerto.once('error', () => reject(new Error('El puerto de pruebas esta ocupado; no se conectara a otro servidor.')));
        puerto.listen(puertoAislado, '127.0.0.1', () => puerto.close(resolve));
    });
    const argumentos = process.argv.includes('--solo-carcasa-offline')
        ? ['-B', '-u', 'pruebas/servidor_arranque_pwa_aislado.py']
        : process.argv.includes('--solo-publicas-candidata')
        ? ['-B', '-u', 'pruebas/previsualizar_mejora_general.py']
        : process.argv.includes('--demo-registro-normal')
        ? ['-B', '-u', 'manage.py', 'demostrar_registro', '--settings=agrokodit.settings_demostracion']
        : process.argv.includes('--django-real-cuadrillas')
        ? ['-B', '-u', '-m', 'administracion.servidor_pruebas_cuadrillas']
        : ['-B', '-u', 'herramientas/locales/previsualizar_planillera.py', ...(['--solo-turnos', '--solo-sync-estados'].some(modo => process.argv.includes(modo)) ? ['--varios-capachos'] : []), ...(['--solo-jefe', '--solo-rrhh', '--solo-gestion-cuadrillas', '--solo-ux-global'].some(modo => process.argv.includes(modo)) ? ['--jefe-cuadrilla'] : []), ...(['--solo-rrhh', '--solo-ux-global'].some(modo => process.argv.includes(modo)) ? ['--recursos-humanos'] : [])];
    if (process.argv.includes('--solo-flujo-cosechas')) argumentos.push('--varios-aportes');
    if (process.argv.includes('--solo-reportes')) argumentos.push('--reportes', '--varios-aportes');
    if (process.argv.includes('--medir-qr') || process.argv.includes('--solo-historial') || process.argv.includes('--solo-perfiles')) argumentos.push('--tarjetas-temporero');
    if (process.argv.includes('--solo-perfiles')) argumentos.push('--jefe-cuadrilla', '--recursos-humanos');
    if (process.argv.includes('--solo-mi-perfil')) argumentos.push('--jefe-cuadrilla', '--recursos-humanos');
    if (process.argv.includes('--solo-tema-neutro') || process.argv.includes('--solo-texto-admin')) argumentos.push('--jefe-cuadrilla', '--recursos-humanos', '--tarjetas-temporero');
    if (process.argv.includes('--solo-navegacion-compartida')) argumentos.push('--jefe-cuadrilla', '--recursos-humanos');
    if (process.argv.includes('--solo-invitaciones')) argumentos.push('--invitaciones', '--recursos-humanos');
    if (process.argv.includes('--solo-autorregistro') && !process.argv.includes('--demo-registro-normal')) argumentos.push('--invitaciones', '--autorregistro');
    if (process.argv.includes('--solo-asignacion-pendiente')) argumentos.push('--recursos-humanos');
    if (process.argv.includes('--solo-asignacion-rrhh')) argumentos.push('--recursos-humanos', '--asignacion-rrhh');
    if (process.argv.includes('--solo-filtros-rrhh')) argumentos.push('--recursos-humanos', '--jefe-cuadrilla');
    if (process.argv.includes('--solo-envios-creacion')) argumentos.push('--recursos-humanos');
    if (process.argv.includes('--solo-selectores')) argumentos.push('--recursos-humanos');
    if (process.argv.includes('--solo-detalle-personal')) argumentos.push('--recursos-humanos', '--jefe-cuadrilla', '--asignacion-rrhh');
    if (process.argv.includes('--solo-opciones')) argumentos.push('--recursos-humanos', '--jefe-cuadrilla');
    if (process.argv.includes('--solo-rendimiento')) argumentos.push('--recursos-humanos', '--jefe-cuadrilla');
    if (process.argv.includes('--solo-sesiones')) argumentos.push('--sesiones', '--jefe-cuadrilla', '--recursos-humanos', '--varios-capachos');
    if (process.argv.includes('--solo-historial')) {
        argumentos.splice(0, argumentos.length, '-B', '-u', '-c', `
import sys
from datetime import datetime, date, time
from unittest.mock import patch
from django.utils import timezone
from herramientas.locales import previsualizar_planillera
from django.core.management import call_command
original = call_command
def comando(nombre, *args, **kwargs):
    if nombre == 'runserver':
        from django.conf import settings
        from django.contrib.auth.models import User
        from administracion.models import Trabajador, Tarifa, RegistroCosecha, Cuadrilla, JornadaCuadrilla, BinCuadrilla
        assert settings.DATABASES['default']['ENGINE']=='django.db.backends.sqlite3' and settings.DATABASES['default']['NAME']==':memory:'
        assert 'agrokodit.settings' not in sys.modules and 'agrokodit.datos' not in sys.modules
        persona=Trabajador.objects.get(usuario__username='22222222-2')
        tarifa=Tarifa.objects.create(nombre='Grafico ficticio', tipo_unidad='capacho', precio=1000)
        def entrega(dia, importe, jornada=None, trabajador=None):
            r=RegistroCosecha.objects.create(trabajador=trabajador or persona, cuartel=persona.cuartel_asignado,
                tarifa=tarifa, cantidad=1, unidad_aplicada='CAPACHO', tarifa_aplicada=importe or 0,
                registrada_en=datetime.combine(dia,time(15),tzinfo=timezone.utc), jornada_cuadrilla=jornada)
            RegistroCosecha.objects.filter(pk=r.pk).update(tarifa_aplicada=importe, fecha=dia)
        entrega(date(2026,11,30),0)
        entrega(date(2026,11,29),None)
        entrega(date(2026,11,28),1000); entrega(date(2026,11,28),None)
        otro=Trabajador.objects.create(rut='67676767-6', usuario=User.objects.create_user(username='grafico-ajeno'), cuartel_asignado=persona.cuartel_asignado)
        for dia,cerrada in [(date(2026,11,27),False),(date(2026,11,26),True)]:
            grupo=Cuadrilla.objects.create(nombre='Solo grafico '+str(dia), cuartel=persona.cuartel_asignado, planillera=User.objects.get(username='11111111-1'), modalidad_pago='COLECTIVO_BIN')
            import uuid
            jornada=JornadaCuadrilla.objects.create(pk=uuid.uuid4(),cuadrilla=grupo,fecha=dia, modalidad_pago='COLECTIVO_BIN',cerrada_en=timezone.now() if cerrada else None)
            entrega(dia,0,jornada); entrega(dia,0,jornada); entrega(dia,0,jornada,otro)
            BinCuadrilla.objects.create(jornada=jornada,planillera=User.objects.get(username='11111111-1'),tarifa_aplicada=10001)
    return original(nombre,*args,**kwargs)
sys.argv=['preview','--tarjetas-temporero']
with patch('django.core.management.call_command',side_effect=comando), patch('django.utils.timezone.now',return_value=datetime(2026,12,3,15,tzinfo=timezone.utc)):
    previsualizar_planillera.main()
`);
    }
    if (process.argv.includes('--solo-paginacion-personal')) {
        // Reutilizar la fixture SQLite actual; las altas son solo preparacion
        // ficticia en memoria, antes de abrir el servidor 8001.
        argumentos.splice(0, argumentos.length, '-B', '-u', '-c', `
import sys
from unittest.mock import patch
from herramientas.locales import previsualizar_planillera
from django.core.management import call_command
original = call_command
def comando(nombre, *args, **kwargs):
    if nombre == 'runserver':
        from django.conf import settings
        from django.contrib.auth.models import User
        from administracion.models import Trabajador
        assert settings.DATABASES['default']['ENGINE'] == 'django.db.backends.sqlite3'
        assert settings.DATABASES['default']['NAME'] == ':memory:'
        assert 'agrokodit.settings' not in sys.modules and 'agrokodit.datos' not in sys.modules
        for n in range(60):
            cuenta = User.objects.create_user(username='pagina-ficticia-'+str(n), first_name='Pagina Persona', last_name=f'{n:03}')
            Trabajador.objects.create(rut=str(50000000+n)+'-1', usuario=cuenta, cargo='Temporero/a')
    return original(nombre, *args, **kwargs)
sys.argv = ['preview', '--recursos-humanos', '--jefe-cuadrilla']
with patch('django.core.management.call_command', side_effect=comando):
    previsualizar_planillera.main()
`);
    }
    servidor = spawn(process.env.AGROKODIT_PYTHON_AISLADO || path.join(raiz, '.venv/Scripts/python.exe'), argumentos, {cwd: raiz, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe']});
    let salida = '';
    servidor.stdout.on('data', valor => { salida += valor; });
    servidor.stderr.on('data', valor => { salida += valor; });
    await esperar(async () => {
        if (servidor.exitCode !== null) throw new Error('La demo local terminó antes de iniciar.');
        if (!salida.includes('Starting development server') &&
            !(process.argv.includes('--solo-carcasa-offline') && salida.includes('ENSAYO WSGI PROTEGIDO:'))) return false;
        return (await fetch(origenFicticio + '/accounts/login/')).ok;
    }, 'demo SQLite en memoria');
    }
    navegador = spawn('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', ['--headless=new', '--disable-gpu', '--disable-background-mode', '--no-first-run', '--no-default-browser-check', '--remote-debugging-port=0', '--user-data-dir=' + path.join(carpeta, 'perfil'), ...(process.argv.includes('--solo-flujo-cosechas') ? ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] : []), 'about:blank'], {windowsHide: true, stdio: 'ignore'});
    const puerto = await esperar(() => {
        const archivo = path.join(carpeta, 'perfil', 'DevToolsActivePort');
        return fs.existsSync(archivo) && fs.readFileSync(archivo, 'utf8').split('\n')[0];
    }, 'Edge headless');
    depuracion = puerto;
    const pestanas = await (await fetch('http://127.0.0.1:' + puerto + '/json/list')).json();
    conexion = new CDP(pestanas.find(p => p.type === 'page').webSocketDebuggerUrl);
    await conexion.enviar('Page.enable'); await conexion.enviar('Network.enable');
    await conexion.enviar('Page.bringToFront');
    if (servidorReal) { await comprobarServidorReal(); return; }
    if (process.argv.includes('--solo-sesiones')) { await probarSesiones(); return; }
    if (process.argv.includes('--solo-perfiles')) { await probarPerfilesResponsivos(); return; }
    if (process.argv.includes('--solo-mi-perfil')) { await probarMiPerfil(); return; }
    if (process.argv.includes('--solo-tema-neutro')) { await probarTemaNeutro(); return; }
    if (process.argv.includes('--solo-texto-admin')) { await probarTextoAdministrador(); return; }
    if (process.argv.includes('--solo-navegacion-compartida')) { await probarNavegacionCompartida(); return; }
    if (process.argv.includes('--solo-publicas-candidata')) { await probarPublicasCandidata(); return; }
    if (process.argv.includes('--solo-historial')) { await probarHistorialTemporero(); return; }
    if (process.argv.includes('--solo-invitaciones')) { await probarInvitaciones(); return; }
    if (process.argv.includes('--solo-autorregistro')) { await probarAutorregistro(); return; }
    if (process.argv.includes('--solo-asignacion-pendiente')) { await probarAsignacionPendiente(); return; }
    if (process.argv.includes('--solo-asignacion-rrhh')) { await probarAsignacionRRHH(); return; }
    if (process.argv.includes('--solo-filtros-rrhh')) { await probarFiltrosRRHH(); return; }
    if (process.argv.includes('--solo-envios-creacion')) { await probarEnviosCreacion(); return; }
    if (process.argv.includes('--solo-opciones')) { await probarOpcionesUsuario(); return; }
    if (process.argv.includes('--solo-detalles')) { await probarDetallesGeograficos(); return; }
    if (process.argv.includes('--solo-ux-operaciones')) { await probarUXOperaciones(); return; }
    if (process.argv.includes('--solo-rendimiento')) { await medirNavegacionLocal(); return; }
    if (process.argv.includes('--solo-sidebar')) { await probarBarraLateral(); return; }
    if (process.argv.includes('--django-real-cuadrillas')) { await probarCacheCuadrillas(); return; }
    if (process.argv.includes('--solo-jefe')) { await probarJefeCuadrilla(); return; }
    if (process.argv.includes('--solo-selectores')) { await probarSelectoresDinamicos(); return; }
    if (process.argv.includes('--solo-detalle-personal')) { await probarDetallePersonal(); return; }
    if (process.argv.includes('--solo-paginacion-personal')) { await probarPaginacionPersonal(); return; }
    if (process.argv.includes('--solo-rrhh')) { await probarRecursosHumanos(); return; }
    if (process.argv.includes('--solo-gestion-cuadrillas')) { await probarGestionCuadrillas(); return; }
    if (process.argv.includes('--solo-flujo-cosechas')) { await probarPWA(); return; }
    if (process.argv.includes('--solo-diagnostico-cosechas')) { await probarPWA(); return; }
    if (process.argv.includes('--solo-busqueda')) { await probarPWA(); return; }
    if (process.argv.includes('--solo-reportes')) { await probarPWA(); return; }
    if (process.argv.includes('--solo-ui-planillera')) { await probarPWA(); return; }
    if (process.argv.includes('--solo-ux-global')) { await probarPWA(); return; }
    if (process.argv.includes('--solo-jornada-ux')) { await probarPWA(); return; }
    if (process.argv.includes('--medir-qr')) { await probarPWA(); return; }
    if (['--solo-pwa', '--solo-offline', '--solo-ajustes', '--solo-recuperacion', '--solo-turnos', '--solo-sync-estados', '--solo-arranque', '--solo-arranque-actualizacion', '--solo-carcasa-offline'].some(modo => process.argv.includes(modo))) { await probarPWA(); return; }
    for (const [rol, usuario] of [['administrador', '88888888-8'], ['temporero', '22222222-2'], ['planillera', '11111111-1']]) {
        if (process.argv.includes('--solo-planillera') && rol !== 'planillera') continue;
        console.log('Revisando ' + rol + ' en Edge con datos ficticios.');
        await tamano(390); await entrar(usuario);
        await conexion.enviar('Page.bringToFront');
        if (process.argv.includes('--solo-ciclo')) {
            for (const ancho of [390, 1440]) { await tamano(ancho); await pausa(700); await regresarDeOtraPestana(rol, ancho); }
            continue;
        }
        for (const ancho of [320, 360, 390, 768, 1024, 1440]) {
            await tamano(ancho); await sinDesbordamiento(rol + ' ' + ancho);
            const estado = await conexion.evaluar(`(() => {const nav=document.querySelector('.navegacion-movil');const sidebar=document.querySelector('.sidebar-animada');return {movil:getComputedStyle(nav).display!=='none',sidebar:sidebar&&getComputedStyle(sidebar).display!=='none'};})()`);
            assert.strictEqual(estado.movil, ancho < 992);
            if (rol === 'administrador') assert.strictEqual(estado.sidebar, ancho >= 992);
            if (rol === 'planillera' && ancho >= 992) await esperar(() => conexion.evaluar('document.getElementById("registroManualCosecha").open'), 'búsqueda en escritorio visible');
            if (ancho === 390 || ancho === 1440) await captura(rol + '-' + ancho);
        }
        await tamano(360);
        if (rol === 'planillera') {
            assert.strictEqual(await conexion.evaluar('document.querySelector(".navegacion-movil .navbar-toggler") === null && document.getElementById("menuMovil") === null'), true);
            assert.ok(await conexion.evaluar('Boolean(document.getElementById("entregas-tab")) && Boolean(document.getElementById("cuadrillas-tab"))'));
            assert.ok(await conexion.evaluar('document.querySelector("#menuPlanillera form").method === "post" && Boolean(document.querySelector("#menuPlanillera [name=csrfmiddlewaretoken]"))'));
        } else if (rol === 'temporero') {
            assert.deepStrictEqual(await conexion.evaluar('Array.from(document.querySelectorAll(".navegacion-inferior a")).map(a=>a.textContent.trim())'), ['Mi jornada', 'Mi QR', 'Mi actividad']);
            assert.strictEqual(await conexion.evaluar('document.querySelector(".navegacion-inferior a:last-child").getAttribute("href")'), '/historial/');
            assert.ok(await conexion.evaluar('document.querySelector("#menuCuenta form").method === "post" && Boolean(document.querySelector("#menuCuenta [name=csrfmiddlewaretoken]"))'));
        } else {
        await conexion.evaluar('document.querySelector(".navbar-toggler").click()');
        await esperar(() => conexion.evaluar('document.getElementById("menuMovil").classList.contains("show")'), 'hamburguesa');
        const enlaces = await conexion.evaluar('Array.from(document.querySelectorAll("#menuMovil .nav-link")).map(el=>el.textContent.trim())');
        assert.strictEqual(enlaces.length, rol === 'administrador' ? 7 : 2);
        const salidaPost = await conexion.evaluar('document.querySelector("#menuMovil form").method === "post" && Boolean(document.querySelector("#menuMovil [name=csrfmiddlewaretoken]"))');
        assert.ok(salidaPost);
        await conexion.evaluar('document.querySelector(".navbar-toggler").click()');
        await pausa(400);
        }
        if (rol === 'administrador') {
            for (const ruta of ['/predios/', '/huertos/', '/cuarteles/', '/trabajadores/', '/cuadrillas/']) {
                await ir(ruta);
                for (const ancho of [360, 1440]) { await tamano(ancho); await sinDesbordamiento('admin ' + ruta + ' ' + ancho); }
            }
            await tamano(360); await ir('/trabajadores/');
            await conexion.evaluar(`document.querySelector('[data-bs-target="#modalNuevoTrabajador"]').click()`);
            await esperar(() => conexion.evaluar('Boolean(document.querySelector(".modal.show"))'), 'modal trabajador');
            await pausa(350);
            await conexion.evaluar(`const predio=document.getElementById('select-predio');predio.value=predio.options[1].value;predio.dispatchEvent(new Event('change'));`);
            await esperar(() => conexion.evaluar('document.getElementById("select-huerto").getBoundingClientRect().height > 0 && document.getElementById("select-huerto").options.length > 1'), 'selector dependiente de huerto');
            const controles = await conexion.evaluar('Array.from(document.querySelectorAll(".modal.show input:not([type=hidden]),.modal.show select")).filter(el=>el.getClientRects().length>0).map(el=>({tipo:el.type,nombre:el.name,alto:el.getBoundingClientRect().height}))');
            assert.ok(controles.every(el=>el.alto>=44), 'Control táctil demasiado pequeño: ' + JSON.stringify(controles));
        }
        if (rol === 'planillera') {
            await tamano(390); await ir('/planillera/');
            assert.strictEqual(await conexion.evaluar('document.getElementById("registroManualCosecha").open'), false);
            await conexion.evaluar('document.querySelector("#registroManualCosecha > summary").click()');
            await tamano(360);
            assert.strictEqual(await conexion.evaluar('document.getElementById("registroManualCosecha").open'), true, 'Mantener abierta la búsqueda al ajustar un ancho móvil.');
            await conexion.evaluar('document.querySelector("#registroManualCosecha > summary").click()');
            assert.ok(await conexion.evaluar('document.getElementById("iniciarQR").getBoundingClientRect().height>=56'));
            await conexion.evaluar(`document.getElementById('id_trabajador').value='22222222-2';document.getElementById('id_trabajador').dispatchEvent(new Event('change'));`);
            assert.ok(await conexion.evaluar('document.getElementById("id_cantidad").readOnly && document.getElementById("id_cantidad").value==="1"'));
            await conexion.evaluar('document.getElementById("cuadrillas-tab").click()');
            await esperar(() => conexion.evaluar('document.getElementById("cuadrillas-panel").classList.contains("active")'), 'pestaña cuadrillas');
            await sinDesbordamiento('cuadrillas móvil');
            await tamano(1440);
            await conexion.evaluar('document.getElementById("entregas-tab").click()');
            await esperar(() => conexion.evaluar('document.getElementById("registroManualCosecha").open'), 'búsqueda abierta en escritorio');
            const alternativas = await conexion.evaluar('({abierto:document.getElementById("registroManualCosecha").open,ancho:innerWidth,movil:matchMedia("(max-width: 991.98px)").matches})');
            assert.strictEqual(alternativas.abierto, true, 'Alternativas en escritorio: ' + JSON.stringify(alternativas));
        }
        console.log('OK ' + rol + ': 320, 360, 390, 768, 1024 y 1440 px; menú por rol y funciones accesibles.');
    }
    console.log('Capturas locales: ' + carpeta);
}

async function medirNavegacionLocal() {
    assert.strictEqual(origen,origenFicticio,'Medición exclusiva del servidor ficticio aislado');
    async function iniciarTraza(){
        const frame=(await conexion.enviar('Page.getFrameTree')).frameTree.frame.id;
        const eventos=[];let completa=false;
        const anterior=conexion.alEvento;
        conexion.alEvento=d=>{
            if(d.method==='Tracing.dataCollected')eventos.push(...d.params.value);
            if(d.method==='Tracing.tracingComplete')completa=true;
            if(anterior)anterior(d);
        };
        await conexion.enviar('Tracing.start',{categories:'devtools.timeline',transferMode:'ReportEvents'});
        return async()=>{
            await conexion.enviar('Tracing.end');await esperar(()=>completa,'finalizar medición de CPU');conexion.alEvento=anterior;
            const hilos=new Set(eventos.filter(e=>(e.args?.data?.frame||e.args?.beginData?.frame)===frame).map(e=>e.pid+':'+e.tid));
            function duracion(nombres){
                if(!hilos.size)return null;
                let total=0;
                for(const hilo of hilos){
                    const intervalos=eventos.filter(e=>e.pid+':'+e.tid===hilo&&e.ph==='X'&&e.dur>0&&nombres.includes(e.name))
                        .map(e=>[e.ts,e.ts+e.dur]).sort((a,b)=>a[0]-b[0]);
                    let inicio=null,fin=0;
                    for(const [a,b] of intervalos){if(inicio===null){inicio=a;fin=b;}else if(a<=fin)fin=Math.max(fin,b);else{total+=fin-inicio;inicio=a;fin=b;}}
                    if(inicio!==null)total+=fin-inicio;
                }
                return Math.round(total/10)/100;
            }
            return {js_ms:duracion(['EvaluateScript','FunctionCall','TimerFire','FireAnimationFrame','EventDispatch','RunMicrotasks']),
                layout_ms:duracion(['Layout']),estilos_ms:duracion(['UpdateLayoutTree','RecalculateStyles']),pintura_ms:duracion(['Paint','PrePaint'])};
        };
    }
    const resultados={};
    const mediana=valores=>valores.sort((a,b)=>a-b)[Math.floor(valores.length/2)];
    for(const [rol,cuenta,rutas] of [
        ['admin','88888888-8',['/','/predios/','/huertos/','/cuarteles/','/trabajadores/','/cuadrillas/']],
        ['rrhh','15151515-0',['/recursos-humanos/']],['jefe','12121212-9',['/jefe-cuadrilla/']],
        ['planillera','11111111-1',['/planillera/']],['temporero','22222222-2',['/']]
    ]){
        await entrar(cuenta);await tamano(1440);
        for(const ruta of rutas){
            await ir(ruta); // Calentar los recursos estáticos, sin cachear las páginas privadas.
            const muestras=[];let recursos,cpuMuestra;
            for(let i=0;i<3;i++){
                const terminar=i===2?await iniciarTraza():null;
                await ir(ruta);await pausa(300);
                if(terminar)cpuMuestra=await terminar();
                const nav=await conexion.evaluar(`(() => {const n=performance.getEntriesByType('navigation')[0];return {ttfb_ms:n.responseStart-n.requestStart,descarga_ms:n.responseEnd-n.responseStart,dom_ms:n.domInteractive-n.responseEnd,carga_ms:n.loadEventEnd-n.startTime};})()`);
                muestras.push(nav);
                recursos=await conexion.evaluar(`(() => {
                    const entradas=performance.getEntriesByType('resource'),repetidas={};
                    for(const r of entradas.filter(r=>r.initiatorType==='fetch'||r.initiatorType==='xmlhttprequest')){const p=new URL(r.name).pathname;repetidas[p]=(repetidas[p]||0)+1;}
                    return {scripts:Array.from(document.scripts).filter(s=>s.src).map(s=>new URL(s.src).pathname),
                        css:Array.from(document.querySelectorAll('link[rel=stylesheet]')).map(s=>new URL(s.href).pathname),peticiones:repetidas};
                })()`);
            }
            const campos=Object.keys(muestras[0]);
            resultados[rol+':'+ruta]={...Object.fromEntries(campos.map(c=>[c,Math.round(mediana(muestras.map(m=>m[c]))*100)/100])),...cpuMuestra,...recursos};
        }
    }
    const archivo=path.join(carpeta,'rendimiento.json');fs.writeFileSync(archivo,JSON.stringify(resultados,null,2));
    console.log('Medianas de tres navegaciones locales, recursos calientes; TTFB incluye transporte local/servidor. DOM incluye esperas de recursos. CPU: una muestra trazada por pantalla; intervalos anidados unidos, JS/render pueden solaparse. '+JSON.stringify(resultados));
    console.log('Métricas sin datos personales: '+archivo);
}

async function probarUXOperaciones() {
    assert.strictEqual(origen,origenFicticio,'Solo Django ficticio con SQLite en memoria');
    await conexion.enviar('Emulation.setFocusEmulationEnabled',{enabled:true});
    await entrar('88888888-8');await ir('/cuadrillas/');
    await conexion.evaluar(`(() => {
        window.__uxMarca=true;window.__uxGet=0;window.__uxDemora=0;window.__uxTiempos=[];
        document.querySelector('#formCuadrilla [name=nombre]').value='Borrador conservado';
        const original=window.fetch.bind(window);window.fetch=async(url,opciones={})=>{
            if(new URL(url,location.href).pathname.includes('/editar/')&&(!opciones.method||opciones.method==='GET')){
                window.__uxGet++;const t=performance.now();
                if(window.__uxDemora)await new Promise(r=>setTimeout(r,window.__uxDemora));
                const respuesta=await original(url,opciones);window.__uxTiempos.push(performance.now()-t);return respuesta;
            }return original(url,opciones);
        };
    })()`);
    const cerrarEdicion=async()=>{
        await esperar(()=>conexion.evaluar('document.getElementById("modalEditarCuadrilla").classList.contains("show")'),'ventana de edición visible');
        await pausa(350);
        await conexion.evaluar(`document.querySelector('#modalEditarCuadrilla .btn-close').click()`);
        await esperar(()=>conexion.evaluar('!document.querySelector(".modal-backdrop")'),'cerrar edición');
    };
    await conexion.evaluar(`document.querySelector('.editar-cuadrilla').click()`);
    await esperar(()=>conexion.evaluar('Boolean(document.getElementById("formEditarCuadrilla"))'),'primera carga real');
    console.log('Edición local: respuesta GET inicial '+Math.round((await conexion.evaluar('window.__uxTiempos'))[0])+' ms.');
    await pausa(350);await cerrarEdicion();
    for(const [tema,ancho] of [['light',1440],['dark',390]]){
        await tamano(ancho);
        const antes=await conexion.evaluar('window.__uxGet');
        await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)};window.__uxDemora=1400;document.querySelector('.editar-cuadrilla').click();document.querySelector('.editar-cuadrilla').click();`);
        await esperar(()=>conexion.evaluar('document.querySelector("#modalEditarCuadrilla .modal-body").getAttribute("aria-busy")==="true"'),'indicador real de carga');
        assert.ok(await conexion.evaluar('Boolean(document.querySelector("#modalEditarCuadrilla .spinner-border"))&&!document.getElementById("formEditarCuadrilla")'));
        await esperar(()=>conexion.evaluar('Boolean(document.getElementById("formEditarCuadrilla"))'),'datos frescos del formulario');
        assert.strictEqual(await conexion.evaluar('window.__uxGet'),antes+1,'Doble clic: un único GET');
        await captura('edicion-actualizada-'+tema+'-'+ancho);
        await conexion.evaluar(`document.querySelector('#formEditarCuadrilla [name=nombre]').value='Cuadrilla UX '+${JSON.stringify(tema)};document.getElementById('formEditarCuadrilla').requestSubmit()`);
        await esperar(()=>conexion.evaluar('!document.querySelector(".modal-backdrop")&&document.getElementById("mensajeCuadrillas").textContent.includes("actualizada")'),'guardado sin recarga');
        assert.ok(await conexion.evaluar('window.__uxMarca&&document.querySelector("#formCuadrilla [name=nombre]").value==="Borrador conservado"'));
    }
    // Cerrar una carga lenta no permite aplicar su respuesta a la siguiente apertura.
    const antesCancelar=await conexion.evaluar('window.__uxGet');
    await conexion.evaluar(`window.__uxDemora=1400;document.querySelector('.editar-cuadrilla').click()`);
    await cerrarEdicion();
    await conexion.evaluar(`window.__uxDemora=0;document.querySelector('.editar-cuadrilla').click()`);
    await esperar(()=>conexion.evaluar('document.querySelector("#formEditarCuadrilla [name=nombre]")?.value==="Cuadrilla UX dark"'),'reabrir con datos actuales después de cancelar');
    assert.strictEqual(await conexion.evaluar('window.__uxGet'),antesCancelar+2);
    await cerrarEdicion();
    async function prepararEliminacion(modo,tema,ancho,vacio=true){
        await ir('/huertos/');
        if(vacio){
            await conexion.evaluar(`(async()=>{const f=document.querySelector('#modalNuevoHuerto form');
                const r=await fetch(f.action,{method:'POST',body:new URLSearchParams({csrfmiddlewaretoken:f.querySelector('[name=csrfmiddlewaretoken]').value,nombre:'Huerto UX '+${JSON.stringify(modo+tema)},predio_id:f.querySelector('select option:not([disabled])').value})});if(!r.ok)throw new Error('Alta ficticia fallida');})()`);
            await ir('/huertos/');
        }
        await tamano(ancho);
        const id=await conexion.evaluar(`Array.from(document.querySelectorAll('[data-huerto-tarjeta]'))${vacio?'.at(-1)':'[0]'}.id`);
        await conexion.evaluar(`(() => {
            document.documentElement.dataset.bsTheme=${JSON.stringify(tema)};
            window.__uxMarca=true;window.__uxPost=0;window.__uxVisible=null;
            document.addEventListener('shown.bs.modal',e=>{window.__uxVisible=e.target.id;});
            document.addEventListener('hidden.bs.modal',e=>{if(window.__uxVisible===e.target.id)window.__uxVisible=null;});
            const original=window.fetch.bind(window);window.fetch=async(url,opciones={})=>{
                if(opciones.method==='POST'&&new URL(url,location.href).pathname.includes('/huertos/eliminar/')){
                    window.__uxPost++;await new Promise(r=>setTimeout(r,900));
                    if(${JSON.stringify(modo)}==='red')throw new TypeError('Fallo ficticio de red');
                    if(${JSON.stringify(modo)}==='http')return new Response(JSON.stringify({ok:false,mensaje:'Error temporal del servidor. Actualiza la lista antes de reintentar.'}),{status:503,headers:{'Content-Type':'application/json'}});
                    if(${JSON.stringify(modo)}==='json')return new Response('respuesta ficticia inválida',{headers:{'Content-Type':'application/json'}});
                    if(${JSON.stringify(modo)}==='csrf')opciones={...opciones,body:new URLSearchParams({csrfmiddlewaretoken:'A'.repeat(64)})};
                    const respuesta=await original(url,opciones);
                    if(${JSON.stringify(modo)}==='acuse')return new Response(JSON.stringify({ok:true,eliminado_id:'incorrecto'}),{headers:{'Content-Type':'application/json'}});
                    return respuesta;
                }return original(url,opciones);
            };
            document.querySelector('#'+${JSON.stringify(id)}+' button[data-bs-target^="#modalOpcionesHuerto"]').click();
        })()`);
        await esperar(()=>conexion.evaluar('window.__uxVisible?.startsWith("modalOpcionesHuerto")&&Boolean(document.querySelector(".modal.show button[form^=eliminar-huerto]"))'),'opciones del huerto');
        await conexion.evaluar(`document.querySelector('.modal.show button[form^=eliminar-huerto]').click()`);
        try {
            await esperar(()=>conexion.evaluar('window.__uxVisible==="modalConfirmarEliminacion"&&!document.getElementById("confirmarEliminacion").disabled'),'confirmar eliminación '+modo);
        } catch(error) {
            console.log('Estado de modal ficticio: '+JSON.stringify(await conexion.evaluar('({ruta:location.pathname,visible:window.__uxVisible,abiertos:Array.from(document.querySelectorAll(".modal.show")).map(e=>e.id),enlace:document.getElementById("confirmarEliminacion")?.getAttribute("form"),posts:window.__uxPost})')));
            throw error;
        }
        return id;
    }
    for(const [tema,ancho] of [['light',1440],['dark',390]]){
        const id=await prepararEliminacion('ok',tema,ancho);
        const cantidad=await conexion.evaluar('document.querySelectorAll("[data-huerto-tarjeta]").length');
        // Cancelar no realiza un POST y devuelve al formulario original.
        await conexion.evaluar(`document.querySelector('#modalConfirmarEliminacion .btn-light').click()`);
        await esperar(()=>conexion.evaluar('window.__uxVisible?.startsWith("modalOpcionesHuerto")&&Boolean(document.querySelector(".modal.show button[form^=eliminar-huerto]"))'),'cancelar conserva huerto');
        assert.strictEqual(await conexion.evaluar('window.__uxPost'),0);
        await conexion.evaluar(`document.querySelector('.modal.show button[form^=eliminar-huerto]').click()`);
        await esperar(()=>conexion.evaluar('window.__uxVisible==="modalConfirmarEliminacion"'),'confirmación tras cancelar');
        await conexion.evaluar(`document.getElementById('confirmarEliminacion').click();document.getElementById('confirmarEliminacion').click()`);
        assert.ok(await conexion.evaluar('document.getElementById("confirmarEliminacion").disabled&&Boolean(document.querySelector("#confirmarEliminacion .spinner-border"))'));
        await esperar(()=>conexion.evaluar(`!document.getElementById(${JSON.stringify(id)})&&document.getElementById('avisoEliminacion')?.classList.contains('text-bg-success')`),'confirmación y tarjeta retirada');
        assert.strictEqual(await conexion.evaluar('window.__uxPost'),1,'Un único POST por confirmación');
        assert.strictEqual(await conexion.evaluar('document.querySelectorAll("[data-huerto-tarjeta]").length'),cantidad-1);
        assert.ok(await conexion.evaluar('window.__uxMarca&&!document.querySelector(".modal.show")'));
        await esperar(()=>conexion.evaluar('Number(getComputedStyle(document.getElementById("avisoEliminacion")).opacity)>.99'),'transición de notificación');
        await captura('huerto-eliminado-'+tema+'-'+ancho);
    }
    for(const [modo,tema,ancho,vacio] of [['bloqueado','dark',320,false],['red','light',1440,true],['http','dark',390,true],['json','light',1440,true],['csrf','light',1440,true],['acuse','dark',390,true]]){
        const id=await prepararEliminacion(modo,tema,ancho,vacio);
        await conexion.evaluar(`document.getElementById('confirmarEliminacion').click();document.getElementById('confirmarEliminacion').click()`);
        await esperar(()=>conexion.evaluar('document.getElementById("avisoEliminacion")?.classList.contains("text-bg-danger")&&!document.getElementById("confirmarEliminacion").disabled'),'error visible '+modo);
        assert.ok(await conexion.evaluar(`Boolean(document.getElementById(${JSON.stringify(id)}))&&window.__uxMarca`),'No retirar tarjeta sin acuse válido');
        assert.strictEqual(await conexion.evaluar('window.__uxPost'),1,'Sin reintentos automáticos');
        if(modo==='bloqueado'){
            assert.ok(await conexion.evaluar('document.querySelector("#modalConfirmarEliminacion .alert-danger").textContent.includes("No se puede eliminar")'));
            await esperar(()=>conexion.evaluar('Number(getComputedStyle(document.getElementById("avisoEliminacion")).opacity)>.99'),'transición de aviso de error');
            await captura('huerto-bloqueado-dark-320');
        }
        if(modo==='acuse'){
            await ir('/huertos/');
            assert.ok(await conexion.evaluar(`!document.getElementById(${JSON.stringify(id)})`),'El servidor eliminó el ficticio; el cliente no fingió confirmar un acuse incorrecto');
        }
    }
    // Predios conserva el envío tradicional y su rechazo por dependencias.
    await ir('/predios/');
    await conexion.evaluar(`window.__uxNativa=true;window.__uxVisible=null;document.addEventListener('shown.bs.modal',e=>{window.__uxVisible=e.target.id});document.querySelector('button[data-bs-target^="#modalOpciones"]').click()`);
    await esperar(()=>conexion.evaluar('window.__uxVisible?.startsWith("modalOpciones")'),'opciones nativas del predio');
    await conexion.evaluar(`document.querySelector('.modal.show button[form^=eliminar-predio]').click()`);
    await esperar(()=>conexion.evaluar('window.__uxVisible==="modalConfirmarEliminacion"'),'confirmación nativa');
    await conexion.evaluar(`document.getElementById('confirmarEliminacion').click()`);
    await esperar(()=>conexion.evaluar('!window.__uxNativa&&document.readyState==="complete"&&location.pathname==="/predios/"&&document.body.textContent.includes("No se puede eliminar")'),'flujo tradicional del predio conservado');
    console.log('OK UX operaciones: carga fresca, un GET ante doble clic, guardado sin recarga y borrador conservado; huertos: confirmación/cancelar, spinner, un POST, éxito real y errores de dependencias/red/HTTP/CSRF/acuse. Escritorio, móvil, claro/oscuro. Capturas: '+carpeta);
}

async function probarDetallesGeograficos() {
    // Solo rutas reales de Django con SQLite en memoria y datos ficticios.
    await entrar('88888888-8');
    for (const [ruta,prefijo,nombre,esperados] of [
        ['/predios/','modalDetallesPredio','Predio de demostración',['Datos ficticios','Huerto de demostración','Superficie de cuarteles']],
        ['/huertos/','modalDetallesHuerto','Huerto de demostración',['Predio de demostración','Capachos','$500','Cuartel de demostración','1 ha']]
    ]) {
        await ir(ruta);
        const selector=`button[data-bs-target^="#${prefijo}"]`;
        const modal=await conexion.evaluar(`document.querySelector(${JSON.stringify(selector)}).getAttribute('data-bs-target')`);
        const nombreActual=await conexion.evaluar(`document.querySelector(${JSON.stringify(modal+' .modal-title')}).textContent.trim()`);
        assert.strictEqual(nombreActual,nombre);
        for (const tema of ['light','dark']) {
            for (const ancho of [320,390,768,1440]) {
                await tamano(ancho);
                await conexion.evaluar('document.documentElement.dataset.bsTheme='+JSON.stringify(tema));
                await conexion.enviar('Page.bringToFront');
                await conexion.evaluar(`(()=>{const m=document.querySelector(${JSON.stringify(modal)});m.dataset.ensayoEstado='abriendo';m.addEventListener('shown.bs.modal',()=>m.dataset.ensayoEstado='abierto',{once:true});document.querySelector(${JSON.stringify(selector)}).click()})()`);
                await esperar(()=>conexion.evaluar(`document.querySelector(${JSON.stringify(modal)}).dataset.ensayoEstado==='abierto' && document.querySelector(${JSON.stringify(modal)}).classList.contains('show')`),'detalles abiertos y transición terminada '+ruta);
                const datos=await conexion.evaluar(`(() => {
                    const m=document.querySelector(${JSON.stringify(modal)}), r=m.querySelector('.modal-dialog').getBoundingClientRect();
                    const fuera=Array.from(m.querySelectorAll('.modal-content *')).filter(el=>{
                        const r=el.getBoundingClientRect();return r.width>0&&r.height>0&&(r.left < -1 || r.right > innerWidth+1);
                    }).length;
                    return {texto:m.textContent,tarjetas:m.querySelectorAll('.detalle-dato').length,etiqueta:Boolean(document.getElementById(m.getAttribute('aria-labelledby'))),
                        formularios:m.querySelectorAll('form').length,izquierda:r.left,derecha:r.right,fuera,ancho:innerWidth,
                        fondo:getComputedStyle(m.querySelector('.modal-content')).backgroundColor,superficie:getComputedStyle(document.documentElement).getPropertyValue('--app-superficie').trim()};
                })()`);
                assert.strictEqual(datos.tarjetas,3);
                assert.strictEqual(datos.formularios,0,'Los detalles no ofrecen operaciones de escritura');
                assert.ok(datos.etiqueta && !datos.texto.includes('Proximamente'));
                assert.ok(esperados.every(texto=>datos.texto.includes(texto)),datos.texto);
                assert.ok(datos.izquierda>=-1&&datos.derecha<=datos.ancho+1&&datos.fuera===0,'Modal sin desbordamiento: '+JSON.stringify(datos));
                assert.strictEqual(datos.fondo,tema==='light'?'rgb(255, 255, 255)':'rgb(28, 48, 37)');
                if((tema==='dark'&&ancho===390)||(tema==='light'&&ancho===1440))await captura('detalles-'+prefijo+'-'+tema+'-'+ancho);
                await conexion.enviar('Page.bringToFront');
                await conexion.evaluar(`(()=>{const m=document.querySelector(${JSON.stringify(modal)});m.addEventListener('hidden.bs.modal',()=>m.dataset.ensayoEstado='cerrado',{once:true});m.querySelector('.modal-footer button').click()})()`);
                await esperar(()=>conexion.evaluar(`document.querySelector(${JSON.stringify(modal)}).dataset.ensayoEstado==='cerrado' && !document.querySelector('.modal.show')`),'detalles cerrados y transición terminada');
            }
        }
        // La ventana existente de edición conserva sus datos y CSRF; no se guarda.
        const opciones=prefijo==='modalDetallesPredio'?'#modalOpciones':'#modalOpcionesHuerto';
        await conexion.evaluar(`document.querySelector('button[data-bs-target^="${opciones}"]').click()`);
        await esperar(()=>conexion.evaluar('Boolean(document.querySelector(".modal.show form input[name=nombre]"))'),'edición conservada');
        assert.strictEqual(await conexion.evaluar('document.querySelector(".modal.show input[name=nombre]").value'),nombre);
        assert.ok(await conexion.evaluar('Boolean(document.querySelector(".modal.show input[name=csrfmiddlewaretoken]"))'));
        await conexion.evaluar(`document.querySelector('.modal.show .btn-close').click()`);await pausa(350);
    }
    // Comprueba vacíos y nombres largos con altas ficticias exclusivas del proceso local.
    await ir('/predios/');
    const nombreLargo='Predio de ensayo sin huertos '+ 'Sector '.repeat(8);
    await conexion.evaluar(`(async()=>{
        const f=document.querySelector('#modalNuevoPredio form');
        const r=await fetch(f.action,{method:'POST',body:new URLSearchParams({csrfmiddlewaretoken:f.querySelector('[name=csrfmiddlewaretoken]').value,nombre:${JSON.stringify(nombreLargo)},ubicacion:'Ubicación ficticia para comprobar nombres extensos en celular'})});
        if(!r.ok)throw new Error('No se pudo preparar el predio ficticio');
    })()`);
    await ir('/predios/');await tamano(320);
    await conexion.evaluar(`Array.from(document.querySelectorAll('button[data-bs-target^="#modalDetallesPredio"]')).at(-1).click()`);
    await esperar(()=>conexion.evaluar('document.querySelector(".modal.show")?.textContent.includes("Este predio aún no tiene huertos asociados.")'),'predio vacío');
    await pausa(350);
    assert.ok(await conexion.evaluar('document.querySelector(".modal.show").textContent.includes("No informada")&&document.querySelector(".modal.show .modal-title").getBoundingClientRect().right<=innerWidth'));
    await conexion.evaluar(`document.querySelector('.modal.show .btn-close').click()`);await pausa(350);
    await ir('/huertos/');
    await conexion.evaluar(`(async()=>{
        const f=document.querySelector('#modalNuevoHuerto form');
        const r=await fetch(f.action,{method:'POST',body:new URLSearchParams({csrfmiddlewaretoken:f.querySelector('[name=csrfmiddlewaretoken]').value,nombre:'Huerto ficticio sin cuarteles',predio_id:f.querySelector('select[name=predio_id] option:not([disabled])').value})});
        if(!r.ok)throw new Error('No se pudo preparar el huerto ficticio');
    })()`);
    await ir('/huertos/');
    await conexion.evaluar(`Array.from(document.querySelectorAll('button[data-bs-target^="#modalDetallesHuerto"]')).at(-1).click()`);
    await esperar(()=>conexion.evaluar('document.querySelector(".modal.show")?.textContent.includes("Este huerto aún no tiene cuarteles asociados.")'),'huerto vacío');
    console.log('OK detalles: Predios y Huertos, datos reales del esquema ficticio local, apertura/cierre, edición intacta, vacíos y nombres largos; 320/390/768/1440 px y ambos temas. Capturas: '+carpeta);
}

async function probarOpcionesUsuario() {
    const tecla = async (key, numero) => {
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key,code:key,windowsVirtualKeyCode:numero,...(key==='Enter'?{text:'\r'}:{})});
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key,code:key,windowsVirtualKeyCode:numero});
    };
    const accesos = {
        rrhh:['/recursos-humanos/','/invitaciones/'],
        jefe:['/jefe-cuadrilla/?seccion=resumen','/jefe-cuadrilla/?seccion=integrantes','/jefe-cuadrilla/?seccion=registros'],
        temporero:[], administrador:[],
    };
    let estados=0;
    for(const [rol,cuenta,ruta,menu] of [
        ['planillera','11111111-1','/planillera/','menuPlanillera'],
        ['rrhh','15151515-0','/recursos-humanos/','menuCuenta'],
        ['jefe','12121212-9','/jefe-cuadrilla/','menuCuenta'],
        ['temporero','22222222-2','/','menuCuenta'],
        ['administrador','88888888-8','/','menuCuenta'],
    ]){
        await entrar(cuenta); await ir(ruta);
        assert.strictEqual(await conexion.evaluar(`Array.from(document.querySelectorAll('form[action="/accounts/logout/"]')).length`),rol==='administrador'?3:1,'Cierres autorizados de '+rol);
        assert.strictEqual(await conexion.evaluar('Boolean(document.getElementById("menuMovil"))'),rol==='administrador');
        if(rol==='administrador') assert.ok(await conexion.evaluar('!!document.querySelector(".sidebar-animada") && !document.getElementById("menuPlanillera")'),'Administrador conserva su barra y Mi perfil, sin opciones de jornada');
        else assert.strictEqual(await conexion.evaluar(`fetch('/cuadrillas/').then(async r=>{await r.arrayBuffer();return r.status})`),403,'El menú no concede permisos administrativos a '+rol);
        for(const tema of ['light','dark']){
            for(const ancho of [320,390,768,1440]){
                await tamano(ancho);
                await conexion.enviar('Page.bringToFront');
                await esperar(()=>conexion.evaluar('document.visibilityState==="visible"'),'pestaña de opciones visible');
                await conexion.evaluar('document.documentElement.dataset.bsTheme='+JSON.stringify(tema));
                const selector=(ancho<992?'.navegacion-movil':rol==='administrador'?'.tema-escritorio':'.navbar.d-lg-flex')+' .boton-configuracion';
                const destino=await conexion.evaluar(`document.querySelector(${JSON.stringify(selector)}).getAttribute('data-bs-target')`);
                assert.strictEqual(destino,'#'+menu);
                assert.ok(await conexion.evaluar(`Boolean(document.querySelector(${JSON.stringify(selector+' .bi-gear')}))`));
                assert.ok(await conexion.evaluar(`(()=>{const b=document.querySelector(${JSON.stringify(selector)});return b.getAttribute('aria-controls')===${JSON.stringify(menu)} && !!b.getAttribute('aria-label')})()`),'Botón etiquetado y asociado a su menú');
                await conexion.evaluar(`window.__opcionesMostradas=false;document.getElementById(${JSON.stringify(menu)}).addEventListener('shown.bs.offcanvas',()=>window.__opcionesMostradas=true,{once:true});document.querySelector(${JSON.stringify(selector)}).focus()`);
                if(tema==='dark') await tecla('Enter',13);
                else await conexion.evaluar(`document.querySelector(${JSON.stringify(selector)}).click()`);
                await esperar(()=>conexion.evaluar('window.__opcionesMostradas'),'tuerquita de '+rol);
                await conexion.evaluar(`Promise.all(document.getElementById(${JSON.stringify(menu)}).getAnimations().map(a=>a.finished))`);
                assert.ok(await conexion.evaluar(`(()=>{const m=document.getElementById(${JSON.stringify(menu)});return m.classList.contains('show') && getComputedStyle(m).transform==='none' && m.getAttribute('role')==='dialog' && m.getAttribute('aria-modal')==='true' && !!document.getElementById(m.getAttribute('aria-labelledby')) && m.contains(document.activeElement)})()`),'Menú estable, etiquetado y foco dentro');
                assert.ok(await conexion.evaluar(`document.querySelector('#'+${JSON.stringify(menu)}+' form[action="/accounts/logout/"]').method==='post' && Boolean(document.querySelector('#'+${JSON.stringify(menu)}+' input[name=csrfmiddlewaretoken]'))`));
                if(rol==='planillera'){
                    assert.ok(await conexion.evaluar('["sincronizarEntregas","respaldarPendientes","prepararJornada","recuperacionJornada"].every(id=>Boolean(document.getElementById(id)))'));
                } else {
                    assert.ok(await conexion.evaluar('!document.getElementById("sincronizarEntregas")&&!document.getElementById("respaldarPendientes")'));
                    assert.ok(await conexion.evaluar('!!document.querySelector(\'#menuCuenta a[href="/mi-perfil/"]\')'),'Mi perfil disponible para '+rol);
                    assert.deepStrictEqual(await conexion.evaluar('Array.from(document.querySelectorAll("#menuCuenta nav a")).map(a=>a.getAttribute("href"))'),accesos[rol],'Solo accesos propios de '+rol);
                    if(rol==='rrhh' || rol==='jefe'){
                        assert.strictEqual(await conexion.evaluar('document.querySelector("#menuCuenta nav").getBoundingClientRect().width>0'),ancho<992,'Accesos operativos en menú solo móvil');
                        assert.strictEqual(await conexion.evaluar('document.querySelector(".secciones-navbar").getBoundingClientRect().width>0'),ancho>=992,'Accesos principales en escritorio');
                    }
                }
                await sinDesbordamiento('opciones '+rol+' '+tema+' '+ancho);
                if((ancho===390&&tema==='dark')||(ancho===1440&&tema==='light'))await captura('opciones-'+rol+'-'+tema+'-'+ancho);
                await conexion.evaluar(`window.__opcionesCerradas=false;document.getElementById(${JSON.stringify(menu)}).addEventListener('hidden.bs.offcanvas',()=>window.__opcionesCerradas=true,{once:true})`);
                if(tema==='dark') await tecla('Escape',27);
                else await conexion.evaluar(`document.querySelector('#'+${JSON.stringify(menu)}+' [data-bs-dismiss="offcanvas"]').click()`);
                await esperar(()=>conexion.evaluar('window.__opcionesCerradas && !document.querySelector(".offcanvas.show") && !document.querySelector(".offcanvas-backdrop")'),'cerrar opciones');
                assert.ok(await conexion.evaluar(`document.activeElement===document.querySelector(${JSON.stringify(selector)})`),'Foco devuelto a la tuerquita');
                estados++;
            }
        }
        if(rol==='administrador'){
            await tamano(390);
            await conexion.evaluar('document.querySelector(".navbar-toggler").click()');
            await esperar(()=>conexion.evaluar('document.getElementById("menuMovil").classList.contains("show")'),'menú administrativo conservado');
            assert.strictEqual(await conexion.evaluar('document.querySelector(".navbar-toggler").getAttribute("aria-expanded")'),'true');
            assert.deepStrictEqual(await conexion.evaluar('Array.from(document.querySelectorAll("#menuMovil .nav-link")).map(a=>a.getAttribute("href"))'),['/','/predios/','/huertos/','/cuarteles/','/trabajadores/','/invitaciones/','/cuadrillas/']);
        }
        await conexion.evaluar(`document.querySelector('#'+${JSON.stringify(menu)}+' form[action="/accounts/logout/"]').requestSubmit()`);
        await esperar(()=>conexion.evaluar('location.pathname==="/accounts/login/"&&Boolean(document.getElementById("formLogin"))'),'cerrar sesión de '+rol);
    }
    console.log('OK opciones: '+estados+' estados, cinco roles; accesos propios sin duplicados en escritorio y disponibles en móvil, Mi perfil administrativo, GET administrativo rechazado para otros roles, POST/CSRF, jornada conservada, clic/Enter/Escape/foco y cierre real de sesión. 320/390/768/1440 claro/oscuro. Capturas: '+carpeta);
}

async function probarAsignacionPendiente() {
    // Solo Django de demostración y SQLite en memoria; sin invitaciones ni PDF.
    await entrar('15151515-0'); await ir('/recursos-humanos/');
    const respuesta = await conexion.evaluar(`(() => {
        const token=document.querySelector('[name=csrfmiddlewaretoken]').value;
        return fetch('/registros/',{method:'POST',body:new URLSearchParams({
            csrfmiddlewaretoken:token,rut:'17171717-5',nombre:'Temporero pendiente',
            apellido:'Ficticio',password:'ClaveTemporal-local-2026!',cargo:'Temporero/a',cuartel_id:''
        })}).then(r=>({estado:r.status}));
    })()`);
    assert.strictEqual(respuesta.estado,200,'Alta tradicional ficticia sin asignación');
    await ir('/recursos-humanos/');
    assert.strictEqual(await conexion.evaluar('document.querySelectorAll(".badge-asignacion-pendiente").length'),1);
    for(const tema of ['light','dark']){
        for(const ancho of [320,390,768,1440]){
            await tamano(ancho);
            await conexion.evaluar('document.documentElement.dataset.bsTheme='+JSON.stringify(tema));
            await pausa(200);
            await sinDesbordamiento('pendientes de asignación '+tema+' '+ancho);
            assert.ok(await conexion.evaluar('Boolean(document.querySelector(".gestion-personal .gestion-filtros")) && getComputedStyle(document.querySelector(".badge-asignacion-pendiente")).color !== getComputedStyle(document.querySelector(".badge-asignacion-pendiente")).backgroundColor'));
            if (ancho===390 || ancho===1440) await captura('personal-'+tema+'-'+ancho);
        }
    }
    await conexion.evaluar('document.getElementById("filtroAsignacionPersonal").value="pendientes";document.getElementById("filtrosPersonal").requestSubmit()');
    await esperar(()=>conexion.evaluar('document.readyState==="complete"&&location.search.includes("asignacion=pendientes")&&document.querySelectorAll(".col-md-4.mb-4").length===1'),'solo el temporero pendiente');
    assert.ok(await conexion.evaluar('document.querySelector(".card-title").textContent.includes("Temporero pendiente")'));
    await conexion.evaluar('document.getElementById("filtroEstadoPersonal").value="inactivos";document.getElementById("filtrosPersonal").requestSubmit()');
    await esperar(()=>conexion.evaluar('document.readyState==="complete"&&location.search.includes("estado=inactivos")&&document.body.textContent.includes("No hay trabajadores disponibles para este filtro.")'),'combinación con inactivos');
    assert.strictEqual(await conexion.evaluar('document.getElementById("filtroAsignacionPersonal").value'),'pendientes');
    assert.strictEqual(await conexion.evaluar('document.querySelectorAll(".badge-asignacion-pendiente").length'),0);
    await entrar('88888888-8'); await ir('/trabajadores/?asignacion=pendientes');
    assert.strictEqual(await conexion.evaluar('document.querySelectorAll(".badge-asignacion-pendiente").length'),1);
    for(const ruta of ['/', '/predios/', '/huertos/', '/cuarteles/', '/cuadrillas/', '/trabajadores/', '/invitaciones/']){
        await ir(ruta);
        assert.ok(await conexion.evaluar('Boolean(document.querySelector(".gestion-pagina"))'));
        if(ruta==='/')assert.ok(await conexion.evaluar('document.querySelector("#contenidoAplicacion").textContent.includes("$10.000")'),'Tarifa con formato chileno, sin modificar el valor');
        for(const tema of ['light','dark']){
            for(const ancho of [390,1440]){
                await tamano(ancho);
                await conexion.evaluar('document.documentElement.dataset.bsTheme='+JSON.stringify(tema));
                await pausa(200);
                await sinDesbordamiento('administración '+ruta+' '+tema+' '+ancho);
                if(ruta==='/' || ruta==='/invitaciones/')await captura('gestion-'+(ruta==='/'?'inicio':'invitaciones-inactivas')+'-'+tema+'-'+ancho);
            }
        }
        if(ruta==='/huertos/'){
            await conexion.evaluar(`document.querySelector('[data-bs-target="#modalNuevoHuerto"]').click()`);
            await esperar(()=>conexion.evaluar('document.getElementById("modalNuevoHuerto").classList.contains("show")'),'formulario de huerto');
            await sinDesbordamiento('formulario de huerto pulido');
            await conexion.evaluar('bootstrap.Modal.getInstance(document.getElementById("modalNuevoHuerto")).hide()');
        }
    }
    console.log('OK asignación pendiente: RRHH/admin, alta tradicional ficticia, etiqueta solo de temporero sin cuartel, filtro combinado y 320/390/768/1440 claro/oscuro. Solo SQLite en memoria; invitaciones/PDF apagados.');
    console.log('OK presentación: panel principal, predios, huertos, cuarteles, cuadrillas, personal e invitaciones inactivas; escritorio/móvil y claro/oscuro. Capturas: '+carpeta);
}

async function probarAutorregistro() {
    // Django real, usuarios ficticios y SQLite en memoria; no utilizar servidor de producción.
    assert.strictEqual(origen,origenFicticio,'Autorregistro solo en el servidor ficticio aislado');
    await conexion.enviar('Emulation.setFocusEmulationEnabled',{enabled:true});
    await ir('/accounts/login/');
    for(const tema of ['light','dark']){
        for(const ancho of [320,390,768,1440]){
            await tamano(ancho);await conexion.evaluar('document.documentElement.dataset.bsTheme='+JSON.stringify(tema));
            const boton=await conexion.evaluar(`(() => {
                const a=document.getElementById('registrarmeLogin'),r=a.getBoundingClientRect(),s=document.querySelector('#formLogin button[type=submit]').getBoundingClientRect();
                return {etiqueta:a.textContent.trim(),tipo:a.tagName,ruta:new URL(a.href).pathname,dentro:Boolean(a.closest('form')),alto:r.height,izquierda:r.left,derecha:r.right,debajo:r.top>=s.bottom};
            })()`);
            assert.deepStrictEqual({etiqueta:boton.etiqueta,tipo:boton.tipo,ruta:boton.ruta,dentro:boton.dentro},{etiqueta:'Registrarme',tipo:'A',ruta:'/registrarse/',dentro:false});
            assert.ok(boton.alto>=44&&boton.izquierda>=0&&boton.derecha<=ancho&&boton.debajo,'Botón accesible debajo del login');
            await sinDesbordamiento('login con invitación '+tema+' '+ancho);
            if((tema==='light'&&ancho===1440)||(tema==='dark'&&ancho===390))await captura('login-registrarme-'+tema+'-'+ancho);
        }
    }
    await conexion.evaluar('document.getElementById("registrarmeLogin").focus()');
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    await esperar(()=>conexion.evaluar('location.pathname==="/registrarse/"&&document.readyState==="complete"&&Boolean(document.getElementById("registroInvitacion"))'),'registro desde el login con teclado');
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_codigo").value'),'','Código manual vacío, sin inventar invitaciones');
    await conexion.evaluar(`(document.getElementById('modalTuInvitacion')?.open ? document.querySelector('#comprobarInvitacion a') : Array.from(document.querySelectorAll('a')).find(a=>a.textContent.includes('Volver al inicio de sesión'))).click()`);
    await esperar(()=>conexion.evaluar('location.pathname==="/accounts/login/"&&document.readyState==="complete"&&Boolean(document.getElementById("registrarmeLogin"))'),'volver al login');
    const abrirPublica = async ruta => {
        const marca = 'publica-' + Date.now();
        await conexion.evaluar('window.__paginaPublica=' + JSON.stringify(marca));
        await conexion.enviar('Page.navigate', {url: origen + ruta});
        await esperar(() => conexion.evaluar('window.__paginaPublica!==' + JSON.stringify(marca) + '&&document.readyState==="complete"&&Boolean(document.querySelector("main"))'), 'página pública cargada');
    };
    await entrar(process.argv.includes('--demo-registro-normal') ? '15151515-0' : '88888888-8'); await ir('/invitaciones/');
    await conexion.evaluar('document.querySelector("#formInvitacion [name=rut]").value="12345678-5";document.getElementById("formInvitacion").requestSubmit()');
    await esperar(() => conexion.evaluar('Boolean(document.getElementById("copiarEnlaceInvitacion"))'), 'invitación ficticia');
    await conexion.evaluar('Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:async texto=>{window.__enlacePrueba=texto;}}});document.getElementById("copiarEnlaceInvitacion").click()');
    await esperar(() => conexion.evaluar('Boolean(window.__enlacePrueba)'), 'enlace copiado');
    const enlace = await conexion.evaluar('window.__enlacePrueba');
    const codigo = new URLSearchParams(new URL(enlace).hash.slice(1)).get('codigo');
    assert.ok(codigo && !new URL(enlace).search, 'El código no viaja en el query del enlace');
    await conexion.enviar('Network.clearBrowserCookies');
    if (process.argv.includes('--demo-registro-normal')) {
        await ir('/accounts/login/');
        await conexion.evaluar('document.getElementById("registrarmeLogin").click()');
        await esperar(() => conexion.evaluar('Boolean(document.getElementById("registroInvitacion"))'), 'registro desde el login normal');
        await conexion.evaluar('document.getElementById("id_codigo").value=' + JSON.stringify(codigo));
    } else {
        await abrirPublica('/registrarse/#codigo=' + encodeURIComponent(codigo));
    }
    await esperar(() => conexion.evaluar('Boolean(document.getElementById("registroInvitacion"))'), 'formulario público');
    assert.strictEqual(await conexion.evaluar('location.hash'), '', 'Se retira el fragmento del historial');
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_codigo").value'), codigo);
    if (await conexion.evaluar('document.documentElement.classList.contains("registro-dos-pasos")')) {
        await probarRegistroDosPasos(codigo, abrirPublica);
        return;
    }
    await conexion.enviar('Browser.grantPermissions', {origin: origen, permissions: ['clipboardReadWrite', 'clipboardSanitizedWrite']});
    await conexion.evaluar(`document.getElementById('id_codigo').value='';document.getElementById('id_codigo').dispatchEvent(new Event('input',{bubbles:true}));navigator.clipboard.writeText(${JSON.stringify(codigo)})`);
    await conexion.evaluar('document.getElementById("id_codigo").focus()');
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'v',code:'KeyV',windowsVirtualKeyCode:86,modifiers:2});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'v',code:'KeyV',windowsVirtualKeyCode:86,modifiers:2});
    await esperar(()=>conexion.evaluar('document.getElementById("id_codigo").value==='+JSON.stringify(codigo)), 'pegado completo del código sin transformarlo');
    assert.strictEqual(await conexion.evaluar('document.querySelectorAll("input[name=codigo]").length'),1,'Un único campo real de código');
    assert.strictEqual(await conexion.evaluar('document.getElementById("entradaCodigoInvitacion").dataset.estado'),'introducido');
    assert.strictEqual(await conexion.evaluar('document.getElementById("contadorCodigoInvitacion").textContent'),'43 / 43');
    await conexion.evaluar('document.getElementById("id_codigo").setSelectionRange(5,6)');
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Backspace',code:'Backspace',windowsVirtualKeyCode:8});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Backspace',code:'Backspace',windowsVirtualKeyCode:8});
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_codigo").value.length'),42);
    await conexion.enviar('Input.insertText',{text:codigo[5]});
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_codigo").value'),codigo);
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'ArrowLeft',code:'ArrowLeft',windowsVirtualKeyCode:37});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'ArrowLeft',code:'ArrowLeft',windowsVirtualKeyCode:37});
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_codigo").selectionStart'),5);
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'ArrowRight',code:'ArrowRight',windowsVirtualKeyCode:39});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'ArrowRight',code:'ArrowRight',windowsVirtualKeyCode:39});
    await conexion.evaluar('document.getElementById("mostrarCodigoInvitacion").focus()');
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r',unmodifiedText:'\r'});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    const visibilidadCodigo=await conexion.evaluar('({tipo:document.getElementById("id_codigo").type,activo:document.getElementById("mostrarCodigoInvitacion").getAttribute("aria-pressed"),foco:document.activeElement.id})');
    assert.deepStrictEqual(visibilidadCodigo,{tipo:'text',activo:'true',foco:'mostrarCodigoInvitacion'},'Mostrar código con teclado');
    await conexion.evaluar('document.getElementById("mostrarCodigoInvitacion").click()');
    assert.strictEqual(await conexion.evaluar('Object.values(localStorage).concat(Object.values(sessionStorage)).some(v=>String(v).includes(document.getElementById("id_codigo").value))'), false);
    for (const tema of ['light', 'dark']) {
        for (const ancho of [320, 390, 768, 1440]) {
            await tamano(ancho);
            await conexion.evaluar('document.documentElement.dataset.bsTheme=' + JSON.stringify(tema));
            await sinDesbordamiento('autorregistro ' + tema + ' ' + ancho);
            if(ancho===390 || ancho===1440) {
                await conexion.evaluar('document.getElementById("id_codigo").focus()');
                await captura('codigo-invitacion-'+tema+'-'+ancho);
            }
        }
    }
    await conexion.evaluar('document.getElementById("mostrarPassword").click()');
    assert.ok(await conexion.evaluar('document.getElementById("id_password").type==="text" && document.getElementById("mostrarPassword").getAttribute("aria-pressed")==="true"'));
    await conexion.evaluar('document.getElementById("mostrarPassword").click()');
    assert.ok(await conexion.evaluar('document.getElementById("id_password").type==="password"'));
    const completar = async (rut, codigoIngresado = codigo) => {
        await conexion.evaluar(`(() => {const f=document.getElementById('registroInvitacion');for(const [k,v] of Object.entries(${JSON.stringify({codigo:codigoIngresado, nombre:'Persona', apellido:'Ficticia', password1:'Montana!2026-segura', password2:'Montana!2026-segura'})}))f.elements[k].value=v;f.elements.rut.value=${JSON.stringify(rut)};f.elements.privacidad.checked=true;setTimeout(()=>f.requestSubmit(),0);return true;})()`);
    };
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    // Solo en el navegador de pruebas: observar el componente ya activado antes
    // de navegar. Luego se libera y se envía al servidor real de SQLite.
    await conexion.evaluar(`window.__enviosCodigoUI=0;window.__retenerCodigoUI=e=>{if(e.target.id==='registroInvitacion'){window.__enviosCodigoUI++;e.preventDefault();}};document.addEventListener('submit',window.__retenerCodigoUI);`);
    await completar('12345678-5','X'.repeat(43));
    await esperar(()=>conexion.evaluar('window.__enviosCodigoUI===1'),'componente activado antes de la navegación');
    console.log('Código UI: pegado y teclado correctos; comprobando un único envío y spinner.');
    assert.ok(await conexion.evaluar('document.getElementById("registroInvitacion").getAttribute("aria-busy")==="true" && document.querySelector("#registroInvitacion button[type=submit]").disabled && document.querySelectorAll("#registroInvitacion .spinner-border").length===1'));
    await esperar(()=>conexion.evaluar('document.getElementById("entradaCodigoInvitacion").dataset.estado==="enviando"'),'estado visual derivado del bloqueo existente');
    assert.strictEqual(await conexion.evaluar('getComputedStyle(document.querySelector("#registroInvitacion .spinner-border")).animationName'),'none');
    await conexion.evaluar('document.getElementById("registroInvitacion").requestSubmit();document.getElementById("registroInvitacion").requestSubmit()');
    assert.strictEqual(await conexion.evaluar('window.__enviosCodigoUI'),1,'Un solo envío, sin duplicar manejadores');
    await captura('codigo-invitacion-enviando');
    await conexion.evaluar('document.removeEventListener("submit",window.__retenerCodigoUI);window.AgroEnvios.finalizar(document.getElementById("registroInvitacion"));setTimeout(()=>document.getElementById("registroInvitacion").requestSubmit(),0);true');
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && document.getElementById("entradaCodigoInvitacion")?.dataset.estado==="error"'),'código inexistente rechazado por Django');
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_codigo").value'),'X'.repeat(43));
    assert.ok(await conexion.evaluar('document.getElementById("registroInvitacion").textContent.includes("La invitación no está disponible") && !document.getElementById("registroInvitacion").textContent.includes("Cuenta creada")'));
    await captura('codigo-invitacion-error');
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[]});
    await completar('12345678-0');
    await esperar(() => conexion.evaluar('Boolean(document.querySelector("#registroInvitacion [role=alert]"))'), 'RUT inválido rechazado');
    assert.ok(await conexion.evaluar('document.getElementById("id_codigo").value==='+JSON.stringify(codigo)+' && document.getElementById("id_password").value===""'), 'Código conservado y oculto; contraseñas no reflejadas');
    await completar('12345678-5');
    await esperar(() => conexion.evaluar('location.pathname==="/accounts/login/" && document.readyState==="complete"'), 'registro confirmado');
    assert.ok(await conexion.evaluar('document.body.textContent.includes("Cuenta creada")'));
    await conexion.evaluar('document.querySelector("#formLogin [name=username]").value="12345678-5";document.querySelector("#formLogin [name=password]").value="Montana!2026-segura";document.getElementById("formLogin").requestSubmit()');
    await esperar(() => conexion.evaluar('location.pathname==="/" && document.readyState==="complete"'), 'login de nuevo temporero');
    assert.strictEqual(await conexion.evaluar('fetch("/invitaciones/",{cache:"no-store"}).then(r=>r.status)'), 403);
    await conexion.enviar('Network.clearBrowserCookies');
    await abrirPublica('/registrarse/');
    await completar('12345678-5');
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && document.getElementById("entradaCodigoInvitacion")?.dataset.estado==="error"'),'código ya usado rechazado por el servidor');
    assert.ok(await conexion.evaluar('!document.body.textContent.includes("Cuenta creada")'));
    await conexion.enviar('Network.clearBrowserCookies');
    await abrirPublica('/privacidad/');
    await tamano(320); await sinDesbordamiento('política de privacidad');
    if (process.argv.includes('--demo-registro-normal')) {
        assert.ok(await conexion.evaluar('document.body.textContent.includes("exclusivamente para pruebas") && document.body.textContent.includes("Mi Empresa (Demostración)") && document.body.textContent.includes("privacidad@example.invalid")'));
        await entrar('15151515-0');
        await ir('/recursos-humanos/?asignacion=pendientes');
        assert.ok(await conexion.evaluar('document.body.textContent.includes("Persona Ficticia") && document.body.textContent.includes("Pendiente de asignación")'));
        for (const ancho of [390, 1440]) {
            await tamano(ancho);
            await sinDesbordamiento('nuevo temporero pendiente ' + ancho);
            await captura('demo-registro-pendiente-' + ancho);
        }
        console.log('OK demostración normal: manage.py, SQLite aislada, invitación de RRHH, código manual desde Registrarme, política ficticia y nuevo temporero pendiente de asignación.');
    }
    console.log('OK autorregistro: Registrarme debajo del login, teclado y regreso; enlace sin query, secretos sin almacenamiento, móvil/escritorio claro/oscuro, ojo accesible, RUT inválido, alta real en Django SQLite, login y permisos de temporero.');
    console.log('OK código: pegado nativo de 43 caracteres, edición y ojo con teclado, introducido sin falso éxito, spinner único y movimiento reducido, código inexistente/usado rechazado y datos conservados. Capturas: '+carpeta);
}

async function probarRegistroDosPasos(codigo, abrirPublica) {
    assert.strictEqual(origen,origenFicticio,'Solo SQLite ficticia');
    const modalAbierto=()=>esperar(()=>conexion.evaluar('document.getElementById("modalTuInvitacion").open && document.getElementById("registroInvitacion").hidden'),'paso uno exclusivo');
    const pasoDos=()=>esperar(()=>conexion.evaluar('!document.getElementById("modalTuInvitacion").open && !document.getElementById("registroInvitacion").hidden && !document.getElementById("invitacionComprobada").hidden'),'respuesta real permite paso dos');
    const errorPrevio=()=>esperar(()=>conexion.evaluar('!document.getElementById("errorComprobacionInvitacion").hidden && !document.getElementById("continuarInvitacion").disabled'),'error corregible en paso uno');
    const poner=async(clave=codigo,rut='12345678-5')=>conexion.evaluar(`(()=>{
        for(const [id,valor] of [['id_codigo',${JSON.stringify(clave)}],['id_rut',${JSON.stringify(rut)}]]){
            const c=document.getElementById(id);c.value=valor;c.dispatchEvent(new Event('input',{bubbles:true}));
        }return true;
    })()`);
    const continuar=()=>conexion.evaluar('document.getElementById("comprobarInvitacion").requestSubmit();true');
    await modalAbierto();
    assert.ok(await conexion.evaluar('document.activeElement.id==="id_codigo" && document.getElementById("invitacionComprobada").hidden && document.querySelectorAll("input[name=codigo]").length===1'));
    assert.ok(await conexion.evaluar('!document.getElementById("registroPausado") && !document.getElementById("cerrarModalInvitacion") && document.querySelector("[data-campo-registro=rut] label").textContent.trim()==="Tu RUT"'));
    await conexion.enviar('Input.dispatchMouseEvent',{type:'mousePressed',x:2,y:2,button:'left',clickCount:1});
    await conexion.enviar('Input.dispatchMouseEvent',{type:'mouseReleased',x:2,y:2,button:'left',clickCount:1});
    assert.ok(await conexion.evaluar('document.getElementById("modalTuInvitacion").open && document.getElementById("registroInvitacion").hidden'),'El fondo no cierra el modal');
    await conexion.enviar('Browser.grantPermissions',{origin:origen,permissions:['clipboardReadWrite','clipboardSanitizedWrite']});
    await conexion.evaluar(`document.getElementById('id_codigo').value='';document.getElementById('id_codigo').dispatchEvent(new Event('input',{bubbles:true}));document.getElementById('id_codigo').focus();navigator.clipboard.writeText(${JSON.stringify(codigo)})`);
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'v',code:'KeyV',windowsVirtualKeyCode:86,modifiers:2});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'v',code:'KeyV',windowsVirtualKeyCode:86,modifiers:2});
    await esperar(()=>conexion.evaluar('document.getElementById("id_codigo").value==='+JSON.stringify(codigo)),'pegado completo en el modal');
    await conexion.evaluar('document.getElementById("id_codigo").setSelectionRange(5,6)');
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Backspace',code:'Backspace',windowsVirtualKeyCode:8});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Backspace',code:'Backspace',windowsVirtualKeyCode:8});
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_codigo").value.length'),42);
    await conexion.enviar('Input.insertText',{text:codigo[5]});
    await conexion.evaluar('document.getElementById("mostrarCodigoInvitacion").focus()');
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r'});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_codigo").type'),'text');
    await conexion.evaluar('document.getElementById("mostrarCodigoInvitacion").click()');
    for(const tema of ['light','dark'])for(const ancho of [320,390,768,1440]){
        await tamano(ancho);await conexion.evaluar('document.documentElement.dataset.bsTheme='+JSON.stringify(tema));
        const medidas=await conexion.evaluar(`(()=>{const r=document.getElementById('modalTuInvitacion').getBoundingClientRect();return{izquierda:r.left,derecha:r.right,ancho:innerWidth,documento:document.documentElement.scrollWidth};})()`);
        assert.ok(medidas.izquierda>=0&&medidas.derecha<=medidas.ancho+1&&medidas.documento<=medidas.ancho+1,'Modal adaptable');
        if(ancho===390||ancho===1440)await captura('paso1-invitacion-'+tema+'-'+ancho);
    }
    await conexion.enviar('Emulation.setDeviceMetricsOverride',{width:390,height:460,deviceScaleFactor:1,mobile:true});
    assert.ok(await conexion.evaluar('document.getElementById("modalTuInvitacion").getBoundingClientRect().height<=innerHeight'),'Modal se adapta a altura de teclado móvil');
    await tamano(390);
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
    await esperar(()=>conexion.evaluar('location.pathname==="/accounts/login/" && !!document.getElementById("formLogin")'),'Escape cancela y lleva al login');
    assert.ok(await conexion.evaluar('!document.getElementById("registroInvitacion") && !document.getElementById("registroPausado")'));
    await abrirPublica('/registrarse/#codigo='+encodeURIComponent(codigo));await modalAbierto();
    await poner();
    // El transporte puede terminar después de cancelar. Nunca debe revelar datos.
    await conexion.evaluar(`window.__fetchCancelarUI=window.fetch;window.fetch=async(url,opciones)=>{if(new URL(url,location.href).pathname.endsWith('/comprobar-invitacion/')){const r=await window.__fetchCancelarUI(url,{...opciones,signal:undefined});await new Promise(ok=>setTimeout(ok,1000));return r;}return window.__fetchCancelarUI(url,opciones);}`);
    await continuar();
    await esperar(()=>conexion.evaluar('document.getElementById("continuarInvitacion").disabled'),'comprobación pendiente antes de cancelar');
    await conexion.evaluar('document.getElementById("cancelarInvitacion").focus()');
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r'});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    await esperar(()=>conexion.evaluar('location.pathname==="/accounts/login/" && !!document.getElementById("formLogin")'),'cancelar comprobación lleva al login');
    await pausa(1200);
    assert.ok(await conexion.evaluar('location.pathname==="/accounts/login/" && !document.getElementById("registroInvitacion")'),'Respuesta tardía no muestra el formulario tras cancelar');
    await abrirPublica('/registrarse/#codigo='+encodeURIComponent(codigo));await modalAbierto();
    const csrf=await conexion.evaluar(`fetch('/registrarse/comprobar-invitacion/',{method:'POST',body:new URLSearchParams({codigo:${JSON.stringify(codigo)},rut:'12345678-5'})}).then(r=>r.status)`);
    assert.strictEqual(csrf,403,'POST previo también exige CSRF');
    await poner();
    await conexion.evaluar(`window.__fetchAccesoUI=window.fetch;window.fetch=(url,opciones)=>{if(new URL(url,location.href).pathname.endsWith('/comprobar-invitacion/')){const cuerpo=new FormData();for(const [k,v] of opciones.body)if(k!=='csrfmiddlewaretoken')cuerpo.append(k,v);return window.__fetchAccesoUI(url,{...opciones,body:cuerpo});}return window.__fetchAccesoUI(url,opciones);}`);
    await continuar();await errorPrevio();
    assert.ok(await conexion.evaluar('document.getElementById("errorComprobacionInvitacion").textContent.includes("verificar el acceso") && document.getElementById("invitacionComprobada").hidden'),'CSRF rechazado no se presenta como código válido');
    await conexion.evaluar('window.fetch=window.__fetchAccesoUI');
    await poner('1234');await continuar();await errorPrevio();
    assert.ok(await conexion.evaluar('document.getElementById("registroInvitacion").hidden && document.getElementById("invitacionComprobada").hidden'));
    await captura('paso1-error-servidor');
    await poner();
    await conexion.evaluar(`window.__fetchInvitacion=window.fetch;window.fetch=async(url,opciones)=>{if(new URL(url,location.href).pathname.endsWith('/comprobar-invitacion/'))throw new TypeError('red ficticia');return window.__fetchInvitacion(url,opciones);}`);
    await continuar();await errorPrevio();
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_codigo").value'),codigo,'Error de conexión conserva código');
    // Incluso si el transporte ignora abort(), una respuesta tardía no valida
    // el código nuevo escrito mientras se comprobaba la pareja anterior.
    await conexion.evaluar(`window.fetch=async(url,opciones)=>{if(new URL(url,location.href).pathname.endsWith('/comprobar-invitacion/')){const r=await window.__fetchInvitacion(url,{...opciones,signal:undefined});await new Promise(ok=>setTimeout(ok,800));return r;}return window.__fetchInvitacion(url,opciones);}`);
    await continuar();
    await esperar(()=>conexion.evaluar('document.getElementById("continuarInvitacion").disabled'),'comprobación anterior en curso');
    await poner('X'.repeat(43));
    await esperar(()=>conexion.evaluar('!document.getElementById("continuarInvitacion").disabled'),'respuesta anterior descartada');
    assert.ok(await conexion.evaluar('document.getElementById("modalTuInvitacion").open && document.getElementById("registroInvitacion").hidden && document.getElementById("invitacionComprobada").hidden'),'La respuesta válida antigua no valida otro código');
    await poner();
    await conexion.evaluar(`window.__comprobacionesUI=0;window.fetch=async(url,opciones)=>{if(new URL(url,location.href).pathname.endsWith('/comprobar-invitacion/')){window.__comprobacionesUI++;await new Promise(r=>setTimeout(r,1200));}return window.__fetchInvitacion(url,opciones);}`);
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    await continuar();
    await conexion.evaluar('document.getElementById("comprobarInvitacion").requestSubmit()');
    assert.strictEqual(await conexion.evaluar('window.__comprobacionesUI'),1);
    assert.ok(await conexion.evaluar('document.querySelectorAll("#comprobarInvitacion .spinner-border").length===1 && document.getElementById("registroInvitacion").hidden && document.getElementById("invitacionComprobada").hidden'));
    assert.strictEqual(await conexion.evaluar('getComputedStyle(document.querySelector("#comprobarInvitacion .spinner-border")).animationName'),'none');
    await captura('paso1-comprobando');await pasoDos();
    await pausa(200);
    assert.ok(await conexion.evaluar('location.pathname==="/registrarse/" && !document.getElementById("registroInvitacion").hidden'),'El cierre por éxito no redirige al login');
    assert.ok(await conexion.evaluar('document.activeElement.id==="id_nombre" && document.getElementById("id_rut").readOnly'));
    await conexion.evaluar('window.fetch=window.__fetchInvitacion');
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[]});
    await conexion.evaluar('document.getElementById("id_nombre").value="Persona conservada";document.getElementById("cambiarInvitacion").click()');await modalAbierto();
    assert.ok(await conexion.evaluar('document.getElementById("invitacionComprobada").hidden && document.getElementById("registroInvitacion").hidden'));
    await poner('X'.repeat(43));await continuar();await errorPrevio();
    await poner();await continuar();await pasoDos();
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_nombre").value'),'Persona conservada');
    for(const tema of ['light','dark'])for(const ancho of [390,1440]){
        await tamano(ancho);await conexion.evaluar('document.documentElement.dataset.bsTheme='+JSON.stringify(tema));
        await sinDesbordamiento('datos personales '+tema+ancho);await captura('paso2-datos-'+tema+'-'+ancho);
    }
    const datosFinales=async(clave2='Distinta!2026')=>conexion.evaluar(`(()=>{const f=document.getElementById('registroInvitacion');f.elements.nombre.value='Persona';f.elements.apellido.value='Ficticia';f.elements.password1.value='Montana!2026-segura';f.elements.password2.value=${JSON.stringify(clave2)};f.elements.privacidad.checked=true;setTimeout(()=>{f.requestSubmit();f.requestSubmit();},0);return true;})()`);
    await datosFinales();
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && document.getElementById("modalTuInvitacion")?.open && !!document.querySelector("#registroInvitacion [role=alert]")'),'error final conserva datos y vuelve a comprobar');
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_nombre").value'),'Persona');
    await continuar();await pasoDos();
    await datosFinales('Montana!2026-segura');
    await esperar(()=>conexion.evaluar('location.pathname==="/accounts/login/" && document.readyState==="complete" && document.body.textContent.includes("Cuenta creada")'),'alta confirmada tras comprobación final del servicio');
    await conexion.evaluar('document.querySelector("#formLogin [name=username]").value="12345678-5";document.querySelector("#formLogin [name=password]").value="Montana!2026-segura";document.getElementById("formLogin").requestSubmit()');
    await esperar(()=>conexion.evaluar('location.pathname==="/" && document.readyState==="complete"'),'temporero creado inicia sesión');
    assert.strictEqual(await conexion.evaluar('fetch("/invitaciones/",{cache:"no-store"}).then(r=>r.status)'),403);
    await conexion.enviar('Network.clearBrowserCookies');await abrirPublica('/registrarse/');await modalAbierto();
    await poner();await continuar();await errorPrevio();
    assert.ok(await conexion.evaluar('document.getElementById("invitacionComprobada").hidden && document.getElementById("registroInvitacion").hidden'),'Invitación consumida no avanza');
    await conexion.enviar('Emulation.setScriptExecutionDisabled',{value:true});
    await conexion.enviar('Page.navigate',{url:origen+'/registrarse/'});
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && !!document.getElementById("registroInvitacion")'),'formulario sin JavaScript');
    assert.ok(await conexion.evaluar('!document.getElementById("registroInvitacion").hidden && !document.getElementById("modalTuInvitacion").open && !!document.querySelector("#registroInvitacion [name=codigo]") && !!document.querySelector("#registroInvitacion [name=rut]")'));
    await conexion.evaluar(`(()=>{const f=document.getElementById('registroInvitacion');for(const [k,v] of Object.entries(${JSON.stringify({codigo,rut:'12.345.678-5',nombre:'Persona',apellido:'Ficticia',password1:'Montana!2026-segura',password2:'Montana!2026-segura'})}))f.elements[k].value=v;f.elements.privacidad.checked=true;f.querySelector('button[type=submit]').focus();return true;})()`);
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r'});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && !!document.querySelector("#registroInvitacion [role=alert]") && !document.getElementById("registroInvitacion").hidden'),'sin JavaScript el servidor rechaza código consumido');
    await conexion.enviar('Emulation.setScriptExecutionDisabled',{value:false});
    await abrirPublica('/privacidad/');
    if(process.argv.includes('--demo-registro-normal')){
        assert.ok(await conexion.evaluar('document.body.textContent.includes("exclusivamente para pruebas")'));
        await entrar('15151515-0');await ir('/recursos-humanos/?asignacion=pendientes');
        assert.ok(await conexion.evaluar('document.body.textContent.includes("Persona Ficticia") && document.body.textContent.includes("Pendiente de asignación")'));
    }
    console.log('OK dos pasos: modal compacto sin tarjeta ni X, fondo sin cierre, Escape/cancelar al login, respuesta tardía ignorada, éxito sin redirección, pegado/teclado, CSRF, error real/red, doble envío, cuenta final/uso único y sin JavaScript. Móvil, escritorio y ambos temas; SQLite ficticia. Capturas: '+carpeta);
}

async function probarInvitaciones() {
    // Las rutas, formularios y plantillas son Django reales; todos los datos viven en SQLite RAM.
    for (const [cuenta, rut] of [['88888888-8', '12345678-5'], ['15151515-0', '99999999-9']]) {
        await tamano(390); await entrar(cuenta); await ir('/invitaciones/');
        assert.ok(await conexion.evaluar('Boolean(document.getElementById("formInvitacion"))'));
        for (const tema of ['light', 'dark']) {
            for (const ancho of [320, 390, 768, 1440]) {
                await tamano(ancho);
                await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
                await pausa(200);
                await sinDesbordamiento('invitaciones ' + tema + ' ' + ancho);
                if(cuenta==='88888888-8' && (ancho===390 || ancho===1440))await captura('invitaciones-form-'+tema+'-'+ancho);
            }
        }
        await conexion.evaluar('document.querySelector("#formInvitacion [name=rut]").value="12345678-0";document.getElementById("formInvitacion").requestSubmit()');
        await esperar(() => conexion.evaluar('document.readyState === "complete" && Boolean(document.querySelector("#formInvitacion [role=alert]"))'), 'RUT inválido rechazado por Django');
        assert.ok(await conexion.evaluar('!document.getElementById("codigoInvitacion")'));
        await conexion.evaluar(`document.querySelector('#formInvitacion [name=rut]').value=${JSON.stringify(rut)};document.getElementById('formInvitacion').requestSubmit()`);
        await esperar(() => conexion.evaluar('document.readyState === "complete" && Boolean(document.getElementById("codigoInvitacion"))'), 'código emitido por el servicio');
        const codigo = await conexion.evaluar('document.getElementById("codigoInvitacion").value');
        assert.ok(/^[A-Za-z0-9_-]{43}$/.test(codigo), 'Código seguro mostrado una sola vez');
        await conexion.evaluar('Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:async texto=>{window.__copiaPrueba=texto;}}});document.getElementById("copiarCodigoInvitacion").click()');
        await esperar(() => conexion.evaluar('document.getElementById("estadoCopiaInvitacion").textContent.includes("copiado")'), 'copia confirmada');
        assert.ok(await conexion.evaluar(`window.__copiaPrueba===${JSON.stringify(codigo)}`), 'Se copia el código correcto');
        const almacenado = await conexion.evaluar(`Object.values(localStorage).concat(Object.values(sessionStorage)).some(v=>String(v).includes(${JSON.stringify(codigo)}))`);
        assert.strictEqual(almacenado, false, 'El código no se persiste en el navegador');
        for (const ancho of [320, 390, 1440]) {
            await tamano(ancho); await sinDesbordamiento('confirmación de invitación ' + ancho);
        }
        await conexion.evaluar('window.dispatchEvent(new PageTransitionEvent("pagehide"))');
        assert.ok(await conexion.evaluar('document.getElementById("codigoInvitacion").value==="" && document.getElementById("copiarCodigoInvitacion").disabled'), 'El secreto se retira al abandonar la página');
        await ir('/invitaciones/');
        assert.ok(await conexion.evaluar(`!document.getElementById('codigoInvitacion')&&!document.body.textContent.includes(${JSON.stringify(codigo)})`), 'Consultar el listado no recupera el código');
        for (const tema of ['light', 'dark']) {
            await tamano(390); await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
            await pausa(200);
            await sinDesbordamiento('listado de invitaciones ' + tema);
            assert.ok(await conexion.evaluar('Array.from(document.querySelectorAll(".gestion-tabla tbody tr")).every(fila=>fila.getBoundingClientRect().height<90)'),'Estados legibles, sin filas estiradas en celular');
            if(cuenta==='88888888-8')await captura('invitaciones-listado-'+tema+'-390');
            await tamano(1440); await sinDesbordamiento('listado de invitaciones escritorio '+tema);
            if(cuenta==='88888888-8')await captura('invitaciones-listado-'+tema+'-1440');
        }
    }
    console.log('OK invitaciones: admin/RRHH, RUT validado por Django, código/copia sin almacenamiento, retiro al salir y listado; 320/390/768/1440 claro/oscuro. Solo SQLite en memoria.');
}


async function probarSelectoresDinamicos() {
    assert.strictEqual(origen, origenFicticio, 'Selectores solo con SQLite ficticio');
    await conexion.enviar('Emulation.setFocusEmulationEnabled', {enabled: true});
    for (const [rol, cuenta, ruta] of [
        ['administrador', '88888888-8', '/trabajadores/'],
        ['rrhh', '15151515-0', '/recursos-humanos/']
    ]) {
        await entrar(cuenta); await ir(ruta); await tamano(390);
        await conexion.evaluar("document.querySelector('[data-bs-target=\"#modalNuevoTrabajador\"]').click()");
        await esperar(() => conexion.evaluar("document.getElementById('modalNuevoTrabajador').classList.contains('show')"), 'modal de alta ' + rol);
        const elegir = (id, valor) => conexion.evaluar(`{const s=document.getElementById(${JSON.stringify(id)});s.value=${JSON.stringify(valor)};s.dispatchEvent(new Event('change'));}`);
        const valores = id => conexion.evaluar(`Array.from(document.getElementById(${JSON.stringify(id)}).options).filter(o=>o.value).map(o=>o.value)`);
        const predio = await conexion.evaluar("document.getElementById('select-predio').options[1].value");
        await elegir('select-predio', predio);
        await esperar(() => conexion.evaluar("!document.getElementById('select-huerto').disabled && document.getElementById('select-huerto').options.length>1"), 'huertos reales ' + rol);
        await elegir('select-huerto', (await valores('select-huerto'))[0]);
        await esperar(() => conexion.evaluar("!document.getElementById('select-cuartel').disabled && document.getElementById('select-cuartel').options.length>1"), 'cuarteles reales ' + rol);
        await conexion.evaluar("document.getElementById('select-cuartel').selectedIndex=1");
        assert.ok(await conexion.evaluar("!!new FormData(document.querySelector('#modalNuevoTrabajador form')).get('cuartel_id')"), 'Campo real preparado para Django');
        for (const tema of ['light', 'dark']) for (const ancho of [320, 1440]) {
            await tamano(ancho);
            await conexion.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)};document.getElementById('div-cuartel').scrollIntoView({block:'nearest'});`);
            await sinDesbordamiento('selectores ' + rol + ' ' + tema + ' ' + ancho);
            await captura('selectores-' + rol + '-' + tema + '-' + ancho);
        }

        const cola = [];
        conexion.alEvento = evento => { if (evento.method === 'Fetch.requestPaused') cola.push(evento.params); };
        await conexion.enviar('Fetch.enable', {patterns: [
            {urlPattern: origen + '/cargar_huertos/*'}, {urlPattern: origen + '/cargar_cuarteles/*'}
        ]});
        await conexion.evaluar(`{
            window.__selectTerminadas=0;window.__selectFetchOriginal=window.fetch;
            window.fetch=(...args)=>window.__selectFetchOriginal(...args).then(r=>{
                if(!r.ok){window.__selectTerminadas++;return r;}
                const json=r.json.bind(r);r.json=()=>json().finally(()=>window.__selectTerminadas++);return r;
            },e=>{window.__selectTerminadas++;throw e;});
            document.getElementById('select-predio').append(new Option('Otro predio ficticio','901'));
        }`);
        const tomar = async () => { await esperar(() => cola.length > 0, 'solicitud de selector'); return cola.shift(); };
        const responder = async (peticion, datos, status = 200) => {
            const antes = await conexion.evaluar('window.__selectTerminadas');
            await conexion.enviar('Fetch.fulfillRequest', {requestId: peticion.requestId, responseCode: status,
                responseHeaders: [{name:'Content-Type',value:'application/json'}], body: Buffer.from(JSON.stringify(datos)).toString('base64')});
            await esperar(() => conexion.evaluar('window.__selectTerminadas>' + antes), 'respuesta procesada');
        };
        const estado = id => conexion.evaluar(`document.getElementById(${JSON.stringify(id)}).getAttribute('aria-busy')`);
        const errorVisible = div => conexion.evaluar(`document.querySelector('#${div} button').hidden===false`);
        const pedir = async (id, valor) => { await elegir(id, valor); return tomar(); };
        let a = await pedir('select-predio', predio), b = await pedir('select-predio', '901');
        assert.ok(await conexion.evaluar("document.getElementById('select-cuartel').disabled && !new FormData(document.querySelector('#modalNuevoTrabajador form')).get('cuartel_id')"), 'No enviar la asignacion anterior durante la carga');
        await responder(b, [{id:501,nombre:'Huerto B ficticio'},{id:502,nombre:'Otro huerto B ficticio'}]);
        await responder(a, [{id:401,nombre:'Huerto A antiguo'}]);
        assert.deepStrictEqual(await valores('select-huerto'), ['501','502'], 'Ignorar A posterior a B');
        assert.strictEqual(await estado('select-huerto'), 'false');

        a = await pedir('select-predio', predio); b = await pedir('select-predio', '901');
        const ultima = await pedir('select-predio', predio);
        await responder(ultima, [{id:501,nombre:'A vigente'},{id:502,nombre:'A vigente segundo'}]);
        await responder(b, [{id:402,nombre:'B anterior'}]); await responder(a, [{id:401,nombre:'A anterior'}]);
        assert.deepStrictEqual(await valores('select-huerto'), ['501','502'], 'Solo la ultima A');

        a = await pedir('select-huerto','501'); b = await pedir('select-huerto','502');
        await responder(b,[{id:702,nombre:'Cuartel B ficticio'}]); await responder(a,[{id:701,nombre:'Cuartel A antiguo'}]);
        assert.deepStrictEqual(await valores('select-cuartel'), ['702'], 'Orden inverso en cuarteles');
        a = await pedir('select-huerto','501'); await elegir('select-predio','');
        await responder(a,[{id:701,nombre:'Cuartel de un predio anterior'}]);
        assert.deepStrictEqual(await valores('select-cuartel'), []);

        a = await pedir('select-predio',predio); b = await pedir('select-predio','901');
        await responder(a,{error:'Error antiguo ficticio'},500);
        assert.strictEqual(await estado('select-huerto'),'true'); assert.strictEqual(await errorVisible('div-huerto'),false);
        await responder(b,[{id:501,nombre:'B vigente'}]);
        a = await pedir('select-predio',predio); await elegir('select-predio','');
        await responder(a,[{id:401,nombre:'Anterior al vaciado'}]);
        assert.deepStrictEqual(await valores('select-huerto'), []);
        assert.strictEqual(await estado('select-huerto'),'false');

        a = await pedir('select-predio',predio); await responder(a,{error:'Fallo ficticio'},503);
        assert.strictEqual(await errorVisible('div-huerto'),true);
        assert.ok(await conexion.evaluar("document.getElementById('select-huerto').disabled && document.getElementById('select-predio').value!==''"));
        await conexion.evaluar("document.querySelector('#div-huerto button').focus()");
        assert.ok(await conexion.evaluar("document.hasFocus() && document.activeElement===document.querySelector('#div-huerto button')"), 'Reintento con foco real de teclado');
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r'});
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
        await responder(await tomar(),[{id:501,nombre:'Huerto recuperado'}]);
        assert.strictEqual(await errorVisible('div-huerto'),false);
        assert.deepStrictEqual(await valores('select-huerto'), ['501']);
        a = await pedir('select-huerto','501');
        await conexion.evaluar("document.querySelector('#modalNuevoTrabajador form').reset()");
        await responder(a,[{id:701,nombre:'Cuartel anterior al reset'}]);
        assert.deepStrictEqual(await valores('select-huerto'), []);
        assert.deepStrictEqual(await valores('select-cuartel'), []);
        assert.strictEqual(await estado('select-cuartel'),'false');
        await conexion.enviar('Fetch.disable'); conexion.alEvento = null;
        console.log('OK selectores ' + rol + ': endpoints reales, orden inverso, A/B/A, vaciar/reset, invalidar cuartel, error viejo, error vigente y reintento con Enter; 320/1440, claro/oscuro.');
    }
    console.log('Capturas y perfiles ficticios: ' + carpeta);
}


async function abrirDetallePersonal(nombre) {
    await conexion.evaluar(`(() => {
        const tarjeta=Array.from(document.querySelectorAll('.personal-tarjeta')).find(c=>c.querySelector('.card-title').textContent.includes(${JSON.stringify(nombre)}));
        const boton=tarjeta.querySelector('[data-detalle-personal]');
        window.__origenDetallePersonal=boton;
        window.__detallePersonalMostrado=false;
        document.getElementById('modalDetallePersonal').addEventListener('shown.bs.modal',()=>window.__detallePersonalMostrado=true,{once:true});
        boton.click();
    })()`);
    await esperar(() => conexion.evaluar("window.__detallePersonalMostrado && !document.querySelector('[data-personal-contenido]').hidden"), 'detalle de ' + nombre);
}
async function cerrarDetallePersonal(teclado = false) {
    if (teclado) await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
    else await conexion.evaluar("document.querySelector('#modalDetallePersonal .modal-footer button').click()");
    await esperar(() => conexion.evaluar("!document.querySelector('.modal-backdrop') && document.activeElement===window.__origenDetallePersonal"), 'cierre y foco de detalle');
}
async function probarPaginacionPersonal() {
    assert.strictEqual(origen, origenFicticio, 'Solo SQLite ficticia');
    await conexion.enviar('Emulation.setFocusEmulationEnabled', {enabled:true});
    await entrar('88888888-8');
    for (const ancho of [1440,320]) for (const tema of ['light','dark']) {
        await tamano(ancho);
        await ir('/trabajadores/?estado=activos&asignacion=pendientes&q=Pagina&pagina=2');
        if (await conexion.evaluar('document.documentElement.dataset.bsTheme')!==tema) await conexion.evaluar('document.querySelector("[data-tema-toggle]").click()');
        assert.strictEqual(await conexion.evaluar('document.querySelectorAll(".personal-tarjeta").length'),25);
        assert.strictEqual(await conexion.evaluar('document.querySelectorAll("[id^=modalOpciones]").length'),25);
        assert.strictEqual(await conexion.evaluar('document.querySelectorAll("#modalDetallePersonal").length'),1);
        const enlace=await conexion.evaluar('document.querySelector("a[rel=next]").href');
        const parametros=new URL(enlace).searchParams;
        for(const [clave,valor] of [['q','Pagina'],['estado','activos'],['asignacion','pendientes'],['pagina','3']]) assert.strictEqual(parametros.get(clave),valor);
        await sinDesbordamiento('Personal paginado '+ancho+' '+tema);
        await captura('personal-pagina2-'+tema+'-'+ancho);
        // Esperar el desplazamiento y el pintado, no capturar durante el scroll.
        await conexion.evaluar(`new Promise(resolve=>{
            document.querySelector('a[rel=next]').scrollIntoView({behavior:'instant',block:'center'});
            requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true)));
        })`);
        assert.ok(await conexion.evaluar("(()=>{const r=document.querySelector('a[rel=next]').getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;})()"),'Controles de pagina dentro de la pantalla');
        await captura('personal-paginacion-controles-'+tema+'-'+ancho);
        // Detalles bajo demanda: cierre con Escape devuelve el foco.
        const nombre=await conexion.evaluar('document.querySelector(".personal-tarjeta .card-title").textContent.trim()');
        await abrirDetallePersonal(nombre);await cerrarDetallePersonal(true);
        // Enter en el enlace cambia de pagina; el fragmento da foco al listado.
        await conexion.evaluar('document.querySelector("a[rel=next]").focus()');
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',text:'\r',windowsVirtualKeyCode:13});
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
        await esperar(()=>conexion.evaluar('location.search.includes("pagina=3")&&document.readyState==="complete"&&!!document.getElementById("resumenPersonal")'),'teclado pagina 3');
        assert.ok(await conexion.evaluar('document.activeElement.id==="listaPersonal"'),'Foco al listado tras paginar');
        assert.strictEqual(await conexion.evaluar('document.querySelectorAll(".personal-tarjeta").length'),10);
        // Buscar fuera de la pagina actual vuelve a la primera del resultado.
        await conexion.evaluar('document.getElementById("busquedaPersonal").value="Pagina Persona 059";document.getElementById("filtrosPersonal").requestSubmit()');
        await esperar(()=>conexion.evaluar('!new URLSearchParams(location.search).has("pagina")&&document.readyState==="complete"&&document.querySelectorAll(".personal-tarjeta").length===1'),'busqueda global');
        assert.ok(await conexion.evaluar('document.querySelector(".personal-tarjeta .card-title").textContent.includes("059")'));
        await conexion.evaluar('document.getElementById("busquedaPersonal").value="Sin coincidencias ficticias";document.getElementById("filtrosPersonal").requestSubmit()');
        await esperar(()=>conexion.evaluar('document.readyState==="complete"&&document.querySelectorAll(".personal-tarjeta").length===0'),'filtro sin resultados');
        assert.strictEqual(await conexion.evaluar('document.querySelectorAll("[id^=modalOpciones]").length'),0);
        assert.ok(await conexion.evaluar('document.getElementById("resumenPersonal").textContent.includes("0 resultados")'));
    }
    // Guardar desde una pagina posterior conserva el contexto y valida en Django.
    await ir('/trabajadores/?estado=todos&q=Pagina&pagina=2');
    await conexion.evaluar(`(()=>{
        window.__opcionAbierta=false;const boton=document.querySelector('.acciones-personal [data-bs-target^="#modalOpciones"]');
        const modal=document.querySelector(boton.dataset.bsTarget);
        window.__opcionPersonal=modal.id;modal.addEventListener('shown.bs.modal',()=>window.__opcionAbierta=true,{once:true});boton.click();
    })()`);
    await esperar(()=>conexion.evaluar('window.__opcionAbierta'),'opciones de pagina posterior');
    assert.strictEqual(await conexion.evaluar('new URL(document.getElementById(window.__opcionPersonal).querySelector("form").action).searchParams.get("pagina")'),'2');
    await conexion.evaluar('document.getElementById(window.__opcionPersonal).querySelector("form").requestSubmit()');
    await esperar(()=>conexion.evaluar('location.pathname==="/trabajadores/"&&new URLSearchParams(location.search).get("pagina")==="2"&&document.readyState==="complete"&&document.body.textContent.includes("Asignaci\\u00f3n y cargo actualizados")'),'editar y conservar pagina');
    assert.strictEqual(await conexion.evaluar('document.getElementById("busquedaPersonal").value'),'Pagina');
    await entrar('15151515-0');await ir('/recursos-humanos/');
    assert.ok(await conexion.evaluar('document.querySelectorAll(".personal-tarjeta").length>25'),'RRHH conserva listado completo');
    assert.ok(await conexion.evaluar('!document.getElementById("busquedaPersonal")&&!document.querySelector("nav[aria-label=\\"Paginaci\\u00f3n de trabajadores\\"]")'));
    for(const ancho of [1440,320])for(const tema of ['light','dark']){
        await tamano(ancho);
        if(await conexion.evaluar('document.documentElement.dataset.bsTheme')!==tema)await conexion.evaluar('document.querySelector("[data-tema-toggle]").click()');
        await sinDesbordamiento('RRHH sin paginar '+ancho+' '+tema);await captura('rrhh-sin-paginacion-'+tema+'-'+ancho);
    }
    console.log('OK paginacion: 4 combinaciones de pantalla/tema, teclado y foco, 25 formularios visibles, busqueda global, filtros y vacios, detalle, edicion en pagina 2 y RRHH completo.');
    console.log('Capturas: '+carpeta);
}

async function probarDetallePersonal() {
    assert.strictEqual(origen,origenFicticio,'Detalle solo con SQLite ficticio');
    await conexion.enviar('Emulation.setFocusEmulationEnabled',{enabled:true});
    for (const [rol,cuenta,ruta] of [['administrador','88888888-8','/trabajadores/'],['rrhh','15151515-0','/recursos-humanos/']]) {
        await entrar(cuenta); await ir(ruta); await tamano(390);
        assert.strictEqual(await conexion.evaluar("document.querySelectorAll('.detalle-personal').length"),1);
        await abrirDetallePersonal('Jefe ficticio');
        assert.strictEqual(await conexion.evaluar("document.querySelectorAll('#modalDetallePersonal .supervision-jefe li').length"),4);
        await cerrarDetallePersonal(true);
        await abrirDetallePersonal('Camila');
        assert.ok(await conexion.evaluar("Array.from(document.querySelectorAll('[data-personal-ubicacion] dd')).every(c=>c.textContent==='Sin asignar')"));
        await cerrarDetallePersonal();
        await abrirDetallePersonal('Trabajador de');
        for (const tema of ['light','dark']) for (const ancho of [320,1440]) {
            await tamano(ancho);
            await conexion.evaluar('document.documentElement.dataset.bsTheme='+JSON.stringify(tema));
            await sinDesbordamiento('detalle personal '+rol+tema+ancho);
            await captura('detalle-personal-'+rol+'-'+tema+'-'+ancho);
        }
        await cerrarDetallePersonal();
        await conexion.evaluar("window.__origenDetallePersonal.focus();window.__detallePersonalMostrado=false;document.getElementById('modalDetallePersonal').addEventListener('shown.bs.modal',()=>window.__detallePersonalMostrado=true,{once:true})");
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r'});
        await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
        await esperar(()=>conexion.evaluar("window.__detallePersonalMostrado && !document.querySelector('[data-personal-contenido]').hidden"),'detalle con Enter');
        await cerrarDetallePersonal(true);
        const cola=[];
        conexion.alEvento=e=>{if(e.method==='Fetch.requestPaused')cola.push(e.params);};
        await conexion.enviar('Fetch.enable',{patterns:[{urlPattern:origen+'/trabajadores/'+'*'+'/detalles/'}]});
        await conexion.evaluar(`{
            window.__detalleTerminadas=0;window.__fetchDetalle=window.fetch;
            window.fetch=(...args)=>window.__fetchDetalle(...args).then(r=>{
                if(!r.ok){window.__detalleTerminadas++;return r;}
                const json=r.json.bind(r);r.json=()=>json().finally(()=>window.__detalleTerminadas++);return r;
            });
        }`);
        const tomar=async()=>{await esperar(()=>cola.length>0,'solicitud de detalle');return cola.shift();};
        const pedir=async nombre=>{
            await conexion.evaluar(`{
                window.__detallePersonalMostrado=false;
                const boton=Array.from(document.querySelectorAll('.personal-tarjeta')).find(c=>c.querySelector('.card-title').textContent.includes(${JSON.stringify(nombre)})).querySelector('[data-detalle-personal]');
                window.__origenDetallePersonal=boton;
                document.getElementById('modalDetallePersonal').addEventListener('shown.bs.modal',()=>window.__detallePersonalMostrado=true,{once:true});boton.click();
            }`);
            const peticion=await tomar();
            await esperar(()=>conexion.evaluar('window.__detallePersonalMostrado'),'modal durante carga');
            assert.ok(await conexion.evaluar("document.querySelector('[data-personal-contenido]').hidden && !document.querySelector('[data-personal-carga]').hidden && !document.querySelector('[data-personal-cuadrillas]').children.length"),'No mostrar datos anteriores al cargar');
            return peticion;
        };
        const responder=async(peticion,datos,status=200)=>{
            const antes=await conexion.evaluar('window.__detalleTerminadas');
            await conexion.enviar('Fetch.fulfillRequest',{requestId:peticion.requestId,responseCode:status,
                responseHeaders:[{name:'Content-Type',value:'application/json'},{name:'Cache-Control',value:'no-store'}],
                body:Buffer.from(JSON.stringify(datos)).toString('base64')});
            await esperar(()=>conexion.evaluar('window.__detalleTerminadas>'+antes),'respuesta de detalle procesada');
        };
        const dato=nombre=>({nombre,rut:'Identificador ficticio',cargo:'Temporero/a',estado:'Activo',tipo:'trabajador',
            supervision_disponible:true,cuadrillas:[],ubicacion:{predio:'Predio ficticio',huerto:'Huerto ficticio',cuartel:'Cuartel ficticio'}});
        const a=await pedir('Jefe ficticio'); await cerrarDetallePersonal(true);
        const b=await pedir('Camila');
        const especial='<img src=x onerror="window.__detalleInseguro=true"> & \u00c1lvarez';
        await responder(b,dato(especial));
        assert.strictEqual(await conexion.evaluar("document.getElementById('tituloDetallePersonal').textContent"),especial);
        assert.ok(await conexion.evaluar("!document.querySelector('#modalDetallePersonal img') && !window.__detalleInseguro"),'Los valores son texto, no HTML');
        await responder(a,dato('Respuesta antigua'));
        assert.strictEqual(await conexion.evaluar("document.getElementById('tituloDetallePersonal').textContent"),especial,'Ignorar respuesta tardia tras cierre/reapertura');
        await cerrarDetallePersonal();
        const c=await pedir('Camila'); await cerrarDetallePersonal();
        const d=await pedir('Jefe ficticio'); await responder(c,{error:'Antiguo'},500);
        assert.ok(await conexion.evaluar("!document.querySelector('[data-personal-carga]').hidden && document.querySelector('[data-personal-error]').hidden"),'Error viejo no cambia carga vigente');
        await responder(d,{error:'Actual'},503);
        assert.ok(await conexion.evaluar("!document.querySelector('[data-personal-error]').hidden && document.querySelector('[data-personal-contenido]').hidden"));
        await captura('detalle-personal-'+rol+'-error');
        await conexion.evaluar("document.querySelector('[data-personal-reintentar]').click()");
        await responder(await tomar(),{...dato('Detalle recuperado'),tipo:'jefe'});
        assert.ok(await conexion.evaluar("!document.querySelector('[data-personal-vacio]').hidden && document.querySelector('[data-personal-vacio]').textContent==='Sin cuadrillas asignadas'"));
        assert.strictEqual(await conexion.evaluar("document.getElementById('tituloDetallePersonal').textContent"),'Detalle recuperado');
        await cerrarDetallePersonal();
        await conexion.enviar('Fetch.disable');conexion.alEvento=null;
        console.log('OK detalle personal '+rol+': modal unico, datos reales/vacios, texto seguro, respuestas fuera de orden, carga/error/reintento, Escape/Enter y foco; 320/1440 claro/oscuro.');
    }
    console.log('Capturas ficticias: '+carpeta);
}

async function probarRecursosHumanos() {
    await tamano(390); await entrar('15151515-0');
    await esperar(() => conexion.evaluar('location.pathname === "/recursos-humanos/"'), 'panel de Recursos Humanos');
    assert.ok(await conexion.evaluar(`!document.querySelector('.sidebar-animada') && !document.querySelector('option[value="Recursos Humanos"]')`));
    assert.ok(await conexion.evaluar(`!document.querySelector('form[action*="/eliminar/"]')`));
    await abrirDetallePersonal('Jefe ficticio');
    const supervision = await conexion.evaluar(`({
        detalle:Array.from(document.querySelectorAll('#modalDetallePersonal .supervision-jefe li')).map(el=>el.textContent.trim()),
        tarjeta:window.__origenDetallePersonal.closest('.card').textContent,
        sinAsignar:document.querySelector('#modalDetallePersonal .detalle-lista').textContent.includes('Sin asignar')
    })`);
    assert.deepStrictEqual(supervision.detalle, ['Cuadrilla de demostraci\u00f3n \u2014 Cuartel de cuadrilla', 'Individual por bines \u2014 Cuartel BIN', 'Individual por capachos \u2014 Cuartel de demostraci\u00f3n', 'Individual por kilos \u2014 Cuartel KG']);
    assert.ok(supervision.tarjeta.includes('4 cuadrillas') && supervision.tarjeta.includes('4 cuarteles'));
    assert.strictEqual(supervision.sinAsignar, false);
    await cerrarDetallePersonal();
    await abrirDetallePersonal('Nombre no registrado');
    const asignaciones = await conexion.evaluar(`({
        detalle:Array.from(document.querySelectorAll('#modalDetallePersonal .asignaciones-planillera li')).map(el=>el.textContent.trim()),
        tarjeta:window.__origenDetallePersonal.closest('.card').textContent,
        sinAsignar:document.querySelector('#modalDetallePersonal .detalle-lista').textContent.includes('Sin asignar')
    })`);
    assert.deepStrictEqual(asignaciones.detalle, ['Cuadrilla de demostraci\u00f3n \u2014 Cuartel de cuadrilla', 'Individual por bines \u2014 Cuartel BIN', 'Individual por cajas \u2014 Cuartel CAJA', 'Individual por capachos \u2014 Cuartel de demostraci\u00f3n', 'Individual por kilos \u2014 Cuartel KG']);
    assert.ok(asignaciones.tarjeta.includes('5 cuadrillas') && asignaciones.tarjeta.includes('5 cuarteles'));
    assert.strictEqual(asignaciones.sinAsignar, false);
    await cerrarDetallePersonal();
    for (const ancho of [320, 390, 768, 1440]) {
        await tamano(ancho); await sinDesbordamiento('RRHH ' + ancho);
        if (ancho === 390 || ancho === 1440) await captura('rrhh-' + ancho);
    }
    await tamano(390);
    await conexion.evaluar(`document.querySelector('.navegacion-movil [data-bs-target="#menuCuenta"]').click()`);
    await esperar(() => conexion.evaluar('document.getElementById("menuCuenta").classList.contains("show")'), 'opciones RRHH');
    assert.deepStrictEqual(await conexion.evaluar('Array.from(document.querySelectorAll("#menuCuenta nav a")).map(el=>el.textContent.trim())'), ['Personal y Trabajadores','Invitaciones']);
    await conexion.evaluar('bootstrap.Offcanvas.getInstance(document.getElementById("menuCuenta")).hide()');
    await esperar(()=>conexion.evaluar('!document.getElementById("menuCuenta").classList.contains("show")'),'cerrar opciones RRHH');
    await pausa(350);
    await conexion.evaluar(`document.querySelector('[data-bs-target="#modalNuevoTrabajador"]').click()`);
    await esperar(() => conexion.evaluar('document.getElementById("modalNuevoTrabajador").classList.contains("show")'), 'alta de trabajador');
    await conexion.evaluar(`const p=document.getElementById('select-predio');p.selectedIndex=1;p.dispatchEvent(new Event('change'));`);
    await esperar(() => conexion.evaluar('document.getElementById("select-huerto").options.length > 1'), 'huertos autorizados RRHH');
    await conexion.evaluar(`const h=document.getElementById('select-huerto');h.selectedIndex=1;h.dispatchEvent(new Event('change'));`);
    await esperar(() => conexion.evaluar('document.getElementById("select-cuartel").options.length > 1 && document.getElementById("div-cuartel").getBoundingClientRect().height > 0'), 'cuarteles autorizados RRHH');
    await conexion.evaluar(`const f=document.querySelector('#modalNuevoTrabajador form');f.querySelector('[name=rut]').value='17171717-5';f.querySelector('[name=nombre]').value='Persona creada en navegador';f.querySelector('[name=apellido]').value='Ficticia';f.querySelector('[name=password]').value='ClaveTemporal-local-2026!';document.getElementById('select-cuartel').selectedIndex=1;f.requestSubmit();`);
    await esperar(() => conexion.evaluar('document.readyState === "complete" && location.pathname === "/recursos-humanos/" && document.body.textContent.includes("Persona creada en navegador")'), 'alta conectada a Django');
    const qr = await conexion.evaluar(`document.getElementById('estado-trabajador-17171717-5').closest('.modal').id`);
    assert.strictEqual(qr, 'modalOpciones17171717-5');
    const detalleQR = await conexion.evaluar(`Array.from(document.querySelectorAll('.card')).find(c=>c.textContent.includes('Persona creada en navegador')).querySelector('a[href*="/trabajadores/qr/"]').getAttribute('href')`);
    for (const [valor, estado] of [['0', 'Inactivo'], ['1', 'Activo']]) {
        await conexion.evaluar(`document.querySelector('[data-bs-target="#modalOpciones17171717-5"]').click()`);
        await esperar(() => conexion.evaluar('document.getElementById("modalOpciones17171717-5").classList.contains("show")'), 'opciones de trabajador');
        assert.strictEqual(await conexion.evaluar(`document.querySelector('#estado-trabajador-17171717-5 [name=activo]').value`), valor);
        await conexion.evaluar(`document.querySelector('button[form="estado-trabajador-17171717-5"]').click()`);
        await esperar(() => conexion.evaluar(`document.readyState === 'complete' && Array.from(document.querySelectorAll('.card')).some(c=>c.textContent.includes('Persona creada en navegador')&&c.querySelector('.badge')?.textContent===${JSON.stringify(estado)})`), estado);
        assert.strictEqual(await conexion.evaluar(`Array.from(document.querySelectorAll('.card')).find(c=>c.textContent.includes('Persona creada en navegador')).querySelector('a[href*="/trabajadores/qr/"]').getAttribute('href')`), detalleQR);
    }
    await conexion.evaluar(`const f=document.getElementById('filtroEstadoPersonal');f.value='inactivos';f.form.requestSubmit();`);
    await esperar(() => conexion.evaluar('document.readyState === "complete" && location.search.includes("inactivos")'), 'filtro de inactivos');
    assert.ok(await conexion.evaluar('!document.body.textContent.includes("Persona creada en navegador") && document.body.textContent.includes("Demostración BIN")'));
    const bloqueos = await conexion.evaluar(`(async()=>await Promise.all(['/cuadrillas/','/planillera/'].map(async ruta=>(await fetch(ruta)).status)))()`);
    assert.deepStrictEqual(bloqueos, [403,403]);
    assert.strictEqual(await conexion.evaluar(`(async()=>new URL((await fetch('/admin/')).url).pathname)()`), '/admin/login/');
    await entrar('88888888-8'); await ir('/trabajadores/');
    assert.ok(await conexion.evaluar(`Boolean(document.querySelector('option[value="Recursos Humanos"]')) && !document.querySelector('form[action*="/eliminar/"]')`));
    await sinDesbordamiento('administrador con desactivación segura');
    console.log('OK RRHH: login propio, alta real local, selectores, filtros, desactivar/reactivar con el mismo QR, permisos separados y 320/390/768/1440 px.');
    console.log('Capturas locales: ' + carpeta);
}

async function probarFlujoCosechas() {
    // Mantener el foco de la pestaña headless: el lector real usa frames de vídeo.
    await conexion.enviar('Emulation.setFocusEmulationEnabled',{enabled:true});
    const pendientes = () => conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,q=db.transaction('pendientes').objectStore('pendientes').getAll();q.onsuccess=()=>{db.close();resolve(q.result);};};})`);
    const red = async offline => {
        fallosOffline.sinRed = offline;
        await conexion.enviar('Network.emulateNetworkConditions',{offline,latency:0,downloadThroughput:-1,uploadThroughput:-1});
        await esperar(()=>conexion.evaluar(`navigator.onLine===${!offline}`),'conectividad del flujo rápido');
    };
    await esperar(()=>conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Jornada preparada")'),'jornada colectiva preparada',60000);
    const paquete = await conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,q=db.transaction('jornadas').objectStore('jornadas').getAll();q.onsuccess=()=>{db.close();resolve(q.result[0]);};};})`);
    const aportantes = paquete.jornada.trabajadores.filter(t=>t.modalidad==='COLECTIVO_BIN');
    assert.strictEqual(aportantes.length,4);
    assert.strictEqual(paquete.jornada.cuadrillas.length,5,'Carga todas las cuadrillas autorizadas');
    const [juan,pedro,tercero,cuarto]=aportantes;
    // Demorar la identificación para observar la cámara antes de recibir los datos.
    await conexion.evaluar(`(() => {
        window.__identificarQRReal=window.AgroJornada.identificar;
        window.__fetchQRReal=window.fetch.bind(window);
        window.__consultasIdentificacionQR=0;
        const demorar=async()=>{
            window.__consultasIdentificacionQR++;
            await new Promise(resolve=>{window.__liberarIdentificacionQR=resolve;});
        };
        window.AgroJornada.identificar=async(...args)=>{
            await demorar();
            return window.__identificarQRReal(...args);
        };
        window.fetch=async(...args)=>{
            if(String(args[0]).includes('/planillera/identificar-qr/')) await demorar();
            return window.__fetchQRReal(...args);
        };
    })()`);
    await conexion.evaluar(`(() => {window.__paginaRapida=true;window.__qrCamara=${JSON.stringify(juan.qr)};window.__lecturasQRPrueba=0;window.jsQR=()=>{window.__lecturasQRPrueba++;return window.__qrCamara?{data:window.__qrCamara}:null;};const abrir=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);window.__pistasCamara=[];navigator.mediaDevices.getUserMedia=async(...args)=>{const flujo=await abrir(...args);window.__pistasCamara.push(flujo.getVideoTracks()[0]);return flujo;};document.getElementById('iniciarQR').click();})()`);
    await esperar(()=>conexion.evaluar('Boolean(window.__liberarIdentificacionQR)'),'consulta de identificación suspendida');
    assert.ok(await conexion.evaluar('document.getElementById("videoQR").srcObject===null && window.__pistasCamara[0].readyState==="ended" && document.getElementById("mensajeQR").textContent==="Identificando trabajador..." && !document.getElementById("id_trabajador_qr").value'),'Cámara liberada antes de terminar la consulta');
    await pausa(300);
    assert.strictEqual(await conexion.evaluar('window.__consultasIdentificacionQR'),1,'Sin consultas repetidas durante la identificación');
    await conexion.evaluar('window.AgroJornada.identificar=window.__identificarQRReal;window.fetch=window.__fetchQRReal;window.__liberarIdentificacionQR()');
    await esperar(()=>conexion.evaluar(`document.getElementById('id_trabajador_qr').value===${JSON.stringify(juan.qr)}`),'identificar desde la cámara');
    assert.ok(await conexion.evaluar('document.getElementById("videoQR").srcObject===null && window.__pistasCamara[0].readyState==="ended" && !document.getElementById("cancelarLecturaQR").hidden'),'La cámara se apaga físicamente al reconocer');
    await conexion.evaluar('document.getElementById("cancelarLecturaQR").click()');
    await esperar(()=>conexion.evaluar('Boolean(document.getElementById("videoQR").srcObject) && document.getElementById("id_trabajador").value===""'),'cancelar sin registrar y reabrir cámara');
    assert.strictEqual(fallosOffline.acuses.length,0);
    await conexion.evaluar('window.__qrCamara=null'); await pausa(300);
    await conexion.evaluar(`window.__qrCamara=${JSON.stringify(juan.qr)}`);
    await esperar(()=>conexion.evaluar(`document.getElementById('id_trabajador_qr').value===${JSON.stringify(juan.qr)} && !document.getElementById('videoQR').srcObject`),'reconocimiento pausado tras cancelar');
    assert.ok(await conexion.evaluar('document.getElementById("botonRegistrarCosecha").textContent==="Registrar 1 capacho" && document.getElementById("id_cantidad").readOnly && document.getElementById("id_cantidad").value==="1"'));
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(async()=>fallosOffline.acuses.length===1 && (await pendientes()).length===0,'primer aporte online confirmado');
    await pausa(500);
    assert.ok(await conexion.evaluar('window.__paginaRapida && document.getElementById("id_trabajador").value===""'),'Sin recarga ni relectura del mismo QR');
    await esperar(()=>conexion.evaluar('Boolean(document.getElementById("videoQR").srcObject) && !document.getElementById("videoQR").paused'),'reactivación automática solo después de confirmar');
    const escanear = async qr => {
        await conexion.enviar('Page.bringToFront');
        await esperar(()=>conexion.evaluar('!document.hidden'),'cámara en pestaña visible');
        // Cambiar de aplicación detiene la cámara por privacidad; reabrirla es una acción explícita.
        // Retirar el QR antes de cancelar/reabrir. Presentarlo primero provocaba
        // una carrera en el propio ensayo: reconocía y cancelaba al siguiente.
        await conexion.evaluar('window.__qrCamara=null;window.__lecturasAntesQR=window.__lecturasQRPrueba;if(!document.getElementById("cancelarLecturaQR").hidden && !document.getElementById("cancelarLecturaQR").disabled) document.getElementById("cancelarLecturaQR").click();else if(!document.getElementById("videoQR").srcObject && !document.getElementById("iniciarQR").disabled) document.getElementById("iniciarQR").click()');
        await esperar(()=>conexion.evaluar('window.__lecturasQRPrueba>window.__lecturasAntesQR && Boolean(document.getElementById("videoQR").srcObject)'),'retirar QR del encuadre antes de presentar otro');
        await conexion.evaluar(`window.__qrCamara=${JSON.stringify(qr)};window.__lecturasAntesQR=window.__lecturasQRPrueba;window.__framePrueba=false;requestAnimationFrame(()=>{window.__framePrueba=true;})`);
        try { await esperar(()=>conexion.evaluar(`document.getElementById('id_trabajador_qr').value===${JSON.stringify(qr)}`),'escáner listo para siguiente trabajador'); }
        catch(error) { console.error(await conexion.evaluar('({mensaje:document.getElementById("mensajeQR").textContent,operacion:document.getElementById("mensajeOffline").textContent,oculta:document.hidden,video:document.getElementById("videoQR").readyState,pista:document.getElementById("videoQR").srcObject?.getVideoTracks()[0]?.readyState,frame:window.__framePrueba,lecturas:window.__lecturasQRPrueba-window.__lecturasAntesQR})')); throw error; }
    };
    await escanear(pedro.qr);
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit();document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(async()=>fallosOffline.acuses.length===2 && (await pendientes()).length===0,'Pedro inmediato y doble clic sin duplicado');
    await escanear(juan.qr); await pausa(5100);
    assert.ok(await conexion.evaluar('document.getElementById("cuentaEntrega").textContent.includes("Podrás registrar")'));
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(()=>conexion.evaluar('document.getElementById("mensajeOffline").textContent.includes("Espera ")'),'cooldown conserva 60 segundos');
    assert.strictEqual(fallosOffline.acuses.length,2);
    await red(true); await escanear(tercero.qr);
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(async()=>(await pendientes()).length===1,'aporte colectivo guardado sin red');
    await escanear(cuarto.qr);
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(async()=>(await pendientes()).length===2,'segundo aporte colectivo offline');
    const guardados = (await pendientes()).map(p=>p.uuid).sort();
    const anterior=conexion, nueva=await anterior.enviar('Target.createTarget',{url:'about:blank'});
    const lista=await(await fetch('http://127.0.0.1:'+depuracion+'/json/list')).json();
    const vieja=lista.find(p=>p.webSocketDebuggerUrl===anterior.ws.url);
    conexion=new CDP(lista.find(p=>p.id===nueva.targetId).webSocketDebuggerUrl);
    await conexion.enviar('Page.enable');await conexion.enviar('Network.enable');await red(true);
    if(vieja)await conexion.enviar('Target.closeTarget',{targetId:vieja.id});
    anterior.ws.close();await conexion.enviar('Page.bringToFront');
    // Edge puede conservar oculta la pestaña nueva; el lector usa frames solo en primer plano.
    await conexion.enviar('Emulation.setFocusEmulationEnabled',{enabled:true});
    await ir('/planillera/');
    await esperar(()=>conexion.evaluar('document.getElementById("estadoJornada").textContent.includes("Pendientes: 2")'),'reapertura conserva aportes');
    assert.deepStrictEqual((await pendientes()).map(p=>p.uuid).sort(),guardados);
    fallosOffline.modo='acuse';await red(false);
    await esperar(async()=>(await pendientes()).length===0 && fallosOffline.acuses.length===5,'sincronizar colectivos con acuse perdido y mismo UUID',60000);
    assert.strictEqual(new Set(fallosOffline.acuses.map(a=>a.confirmado)).size,4);
    assert.strictEqual(fallosOffline.acuses.filter(a=>a.creado).length,4);
    const revisionesAntesDeManual=(fallosOffline.preparaciones||[]).length;
    await ir('/planillera/');
    // Esperar la actualización inicial del catálogo antes de probar otro flujo de búsqueda.
    await esperar(async()=>(fallosOffline.preparaciones||[]).length>revisionesAntesDeManual &&
        await conexion.evaluar('!document.getElementById("prepararJornada").disabled && document.getElementById("preparacionVisible").textContent==="Listo para trabajar sin conexión"'),
        'catálogo inicial listo para la prueba manual',60000);
    const qrCaja = await conexion.evaluar('JSON.parse(document.getElementById("datosTrabajadoresCosecha").textContent)["44444444-4"].qr_uuid');
    await buscarYSeleccionarTrabajador('44444444-4');
    await esperar(()=>conexion.evaluar('document.getElementById("id_trabajador").value==="44444444-4"'),'identificación manual en otra unidad');
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_cantidad").readOnly'),false);
    fallosOffline.perderAcuseRapido = true;
    await conexion.evaluar('window.__manualSinRecarga=true;document.getElementById("id_cantidad").value="6";document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(()=>conexion.evaluar('!document.getElementById("errorRegistroCosecha").hidden && document.getElementById("explicacionRegistroCosecha").textContent.includes("No se pudo confirmar")'),'rechazo con explicación específica y formulario conservado');
    const claveNativa = await conexion.evaluar('document.getElementById("id_entrega_uuid").value');
    assert.strictEqual(fallosOffline.acusesNativos.length,1,'La cosecha ya llegó antes de perderse el acuse');
    await conexion.evaluar('window.jsQR=()=>null;document.getElementById("cancelarLecturaQR").click()');
    await esperar(()=>conexion.evaluar('Boolean(document.getElementById("videoQR").srcObject)'),'cancelar después de respuesta incierta sin borrar el UUID reservado');
    await conexion.evaluar(`window.jsQR=()=>({data:${JSON.stringify(qrCaja)}})`);
    try {
        await esperar(()=>conexion.evaluar(`document.getElementById('id_trabajador_qr').value===${JSON.stringify(qrCaja)} && !document.getElementById('videoQR').srcObject`),'volver a escanear la misma entrega incierta');
    } catch (error) {
        console.error('Diagnóstico aislado de cámara:',await conexion.evaluar(`({mensaje:document.getElementById('mensajeQR').textContent,conectada:navigator.onLine,oculta:document.hidden,video:document.getElementById('videoQR').readyState,pausado:document.getElementById('videoQR').paused,flujo:Boolean(document.getElementById('videoQR').srcObject),identificado:Boolean(document.getElementById('id_trabajador_qr').value)})`));
        throw error;
    }
    await esperar(()=>conexion.evaluar('document.getElementById("cuentaEntrega").textContent.includes("sigue sin confirmar")'),'permitir idempotencia antes del cooldown incluso tras cancelar y reescanear');
    await pausa(5100);
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(()=>conexion.evaluar('document.getElementById("mensajeOffline").textContent.includes("No se duplicó")'),'reintento nativo confirma con el mismo UUID');
    assert.strictEqual(fallosOffline.acusesNativos.length,2);
    assert.ok(fallosOffline.acusesNativos.every(a=>a.confirmado===claveNativa));
    assert.strictEqual(fallosOffline.acusesNativos.filter(a=>a.creado).length,1);
    assert.ok(await conexion.evaluar('window.__manualSinRecarga && Boolean(document.querySelector(".formBinCuadrilla"))'));
    await sinDesbordamiento('registro rápido móvil');
    console.log('OK cosechas rápidas: cámara pausada al reconocer, cancelar, confirmar y reactivar, QR colectivos, doble clic, 60 s, offline, reapertura, acuse perdido, reintento nativo sin duplicados, cajas manuales y bines separados.');
}

async function probarDiagnosticoCosechas() {
    // Forzar la ruta real del formulario rápido, sin paquete offline preparado.
    const qr = await conexion.evaluar('JSON.parse(document.getElementById("datosTrabajadoresCosecha").textContent)["66666666-6"].qr_uuid');
    const identificar = async () => {
        await buscarYSeleccionarTrabajador('66666666-6');
        await esperar(()=>conexion.evaluar(`document.getElementById('id_trabajador_qr').value===${JSON.stringify(qr)} && document.getElementById('id_cantidad').value==='1'`),'QR individualiza el aporte colectivo sin paquete');
    };
    await identificar();
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(()=>Boolean(fallosOffline.acusesNativos?.length===1),'primera entrega rápida guardada por Django');
    await esperar(()=>conexion.evaluar('document.getElementById("id_trabajador").value===""'),'confirmación y formulario listo');
    await identificar();
    await esperar(()=>conexion.evaluar('document.getElementById("cuentaEntrega").textContent.includes("Podrás registrar") && document.getElementById("botonRegistrarCosecha").disabled'),'última entrega del QR mantiene el cooldown visible');
    await pausa(5100);
    // Saltar solo el botón deshabilitado para verificar que Django protege igualmente.
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(()=>conexion.evaluar('!document.getElementById("errorRegistroCosecha").hidden && document.getElementById("explicacionRegistroCosecha").textContent.startsWith("Espera ")'),'motivo real de rechazo visible sin mensaje genérico');
    assert.ok(await conexion.evaluar('document.getElementById("detalleSeguroRegistro").textContent.includes("Este intento no creó una cosecha nueva")'));
    assert.strictEqual(fallosOffline.acusesNativos.length,1);
    const texto = await conexion.evaluar('document.getElementById("errorRegistroCosecha").textContent');
    assert.ok(!texto.includes(qr) && !texto.includes('66666666-6') && !texto.includes('HTTP'));
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_cantidad").value'),'1');
    assert.strictEqual(await conexion.evaluar('document.getElementById("cancelarLecturaQR").disabled'),false);
    console.log('OK diagnóstico: QR conserva última entrega, cantidad y formulario correctos; Django rechaza por cooldown, explica los segundos y confirma que no creó otra cosecha. Sin RUT, UUID ni HTTP en el detalle visible.');
}

async function probarUIPlanillera() {
    const datosLocales = almacen => conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,q=db.transaction(${JSON.stringify(almacen)}).objectStore(${JSON.stringify(almacen)}).getAll();q.onsuccess=()=>{db.close();resolve(q.result);};};})`);
    const red = async offline => {
        fallosOffline.sinRed=offline;
        await conexion.enviar('Network.emulateNetworkConditions',{offline,latency:0,downloadThroughput:-1,uploadThroughput:-1});
        await esperar(()=>conexion.evaluar(`navigator.onLine===${!offline}`),'conectividad UI');
    };
    await esperar(()=>conexion.evaluar('document.getElementById("preparacionVisible").textContent==="Listo para trabajar sin conexión"'),'estado compacto preparado',60000);
    assert.ok(await conexion.evaluar('!document.getElementById("entregasPendientes").open && !document.getElementById("opcionesJornada").open && document.getElementById("soporteJornada").hidden'));
    assert.ok(await conexion.evaluar('document.getElementById("contadorPendientes").textContent==="0" && document.body.classList.contains("planillera-ui")'));
    for (const tema of ['light','dark']) {
        await conexion.enviar('Emulation.setEmulatedMedia',{features:[{name:'prefers-color-scheme',value:tema}]});
        for (const ancho of [320,360,390,768,1440]) {
            await tamano(ancho); await conexion.evaluar('window.scrollTo(0,0)');
            await sinDesbordamiento('planillera compacta '+tema+' '+ancho);
            const vista=await conexion.evaluar(`(() => {
                const rgb=texto=>texto.match(/[\\d.]+/g).slice(0,3).map(Number);
                const luz=valor=>rgb(valor).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;}).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
                const cuerpo=getComputedStyle(document.body),estado=getComputedStyle(document.getElementById('preparacionVisible'));
                const contraste=(a,b)=>(Math.max(a,b)+.05)/(Math.min(a,b)+.05);
                const boton=document.getElementById('iniciarQR').getBoundingClientRect();
                return {fondo:luz(cuerpo.backgroundColor),contraste:contraste(luz(cuerpo.color),luz(cuerpo.backgroundColor)),
                    contrasteEstado:contraste(luz(estado.color),luz(estado.backgroundColor)),boton:boton.bottom,alto:innerHeight};
            })()`);
            assert.ok(vista.contraste>=4.5 && vista.contrasteEstado>=4.5,'Texto legible '+tema);
            assert.ok(await conexion.evaluar('getComputedStyle(document.documentElement).backgroundColor===getComputedStyle(document.body).backgroundColor'),'El fondo raíz conserva el tema al final de la pantalla');
            // Comprobar el píxel pintado, sin depender del redondeo del viewport emulado.
            await conexion.evaluar('document.querySelector(".toast-container").style.visibility="hidden"');
            const imagenFondo=await conexion.enviar('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
            await conexion.evaluar('document.querySelector(".toast-container").style.visibility=""');
            const fondoPintado=await conexion.evaluar(`(async()=>{const i=new Image();i.src='data:image/png;base64,${imagenFondo.data}';await i.decode();const c=document.createElement('canvas');c.width=i.width;c.height=i.height;const x=c.getContext('2d');x.drawImage(i,0,0);return Array.from(x.getImageData(7,c.height-24,1,1).data).slice(0,3);})()`);
            // Excluir la notificación y el borde del navegador al comprobar el fondo.
            assert.ok(tema==='dark'?Math.max(...fondoPintado)<120:Math.min(...fondoPintado)>180,'Sin franja clara ni cambio de fondo: '+tema+' '+ancho+' '+JSON.stringify(fondoPintado));
            assert.ok(tema==='dark'?vista.fondo<.1:vista.fondo>.8,'Fondo de tema correcto');
            if(ancho<992)assert.ok(vista.boton>0 && vista.boton<vista.alto,'Escanear sin desplazarse');
            if(ancho===390 || ancho===1440)await captura('planillera-compacta-'+tema+'-'+ancho);
        }
    }
    await tamano(390);
    const paquete=(await datosLocales('jornadas'))[0];
    const trabajador=paquete.jornada.trabajadores.find(t=>t.modalidad==='COLECTIVO_BIN');
    await red(true);
    await conexion.evaluar(`document.querySelector('#registroManualCosecha > summary').click();const s=document.getElementById('id_trabajador');s.value=${JSON.stringify(trabajador.qr)};s.dispatchEvent(new Event('change'));`);
    assert.ok(await conexion.evaluar('!document.getElementById("registroManualCosecha").open && document.getElementById("campoCantidadCosecha").hidden && document.getElementById("id_cantidad").value==="1"'));
    assert.strictEqual(await conexion.evaluar('document.getElementById("nombreTrabajadorEntrega").textContent'),trabajador.nombre);
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(()=>conexion.evaluar('document.getElementById("contadorPendientes").textContent==="1"'),'contador compacto de entrega offline');
    const original=(await datosLocales('pendientes'))[0];
    const errorFicticio='HTTP 409 '+original.uuid+' RUT 12.345.678-9 firma=secreto_ficticio';
    await conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,tx=db.transaction('pendientes','readwrite'),s=tx.objectStore('pendientes'),q=s.get(${JSON.stringify(original.uuid)});q.onsuccess=()=>s.put({...q.result,error:${JSON.stringify(errorFicticio)}});tx.oncomplete=()=>{db.close();resolve();};};});`);
    await conexion.evaluar('window.dispatchEvent(new Event("pageshow"))');
    await esperar(()=>conexion.evaluar('document.getElementById("diagnosticosPendientes").textContent.includes("[protegido]")'),'diagnóstico secundario saneado');
    await conexion.evaluar('document.querySelector("#entregasPendientes > summary").click()');
    const fila=await conexion.evaluar('document.getElementById("listaPendientes").textContent');
    assert.ok(fila.includes(trabajador.nombre) && fila.includes('1 capacho'));
    assert.ok(!/HTTP|UUID|firma|12\.345\.678-9/.test(fila) && !fila.includes(original.uuid),'Pendientes simples sin códigos');
    await captura('planillera-pendientes-oscuro-390');
    await conexion.evaluar('bootstrap.Offcanvas.getOrCreateInstance(document.getElementById("menuPlanillera")).show()');
    await esperar(()=>conexion.evaluar('document.getElementById("menuPlanillera").classList.contains("show")'),'opciones de jornada visibles');
    await conexion.evaluar('document.querySelector("#recuperacionJornada > summary").click();document.getElementById("abrirSoporteJornada").click()');
    const soporte=await conexion.evaluar('document.getElementById("soporteJornada").textContent');
    assert.ok(!soporte.includes(original.uuid) && !soporte.includes('12.345.678-9') && !soporte.includes('secreto_ficticio'));
    assert.strictEqual((await datosLocales('pendientes'))[0].error,errorFicticio,'La presentación no borra ni reescribe diagnósticos originales');
    await conexion.enviar('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:carpeta});
    await conexion.evaluar('document.getElementById("respaldarPendientes").click()');
    const respaldo=await esperar(()=>fs.readdirSync(carpeta).find(n=>n.startsWith('agrokodit-pendientes-')&&n.endsWith('.json')),'respaldo accesible desde Opciones');
    assert.strictEqual(JSON.parse(fs.readFileSync(path.join(carpeta,respaldo),'utf8')).pendientes[0].uuid,original.uuid);
    await conexion.evaluar('bootstrap.Offcanvas.getInstance(document.getElementById("menuPlanillera")).hide()');
    await pausa(400);
    await red(false);
    await esperar(async()=>(await datosLocales('pendientes')).length===0 && await conexion.evaluar('document.getElementById("contadorPendientes").textContent==="0"'),'sincronización automática conserva UUID desde la interfaz compacta',60000);
    assert.strictEqual(fallosOffline.acuses[0].confirmado,original.uuid);
    await conexion.evaluar('document.getElementById("cuadrillas-tab").click()');
    await esperar(()=>conexion.evaluar('document.getElementById("cuadrillas-panel").classList.contains("active")'),'pestaña de bines');
    assert.strictEqual(await conexion.evaluar('document.getElementById("binesCompletadosHoy").textContent'),'0','Aportar capachos no registra bines');
    assert.ok(await conexion.evaluar('!document.getElementById("registrosCuadrilla").open && !document.getElementById("cierreJornadaCuadrilla").open'));
    assert.ok(await conexion.evaluar('document.querySelector(".estado-ganancias").textContent.includes("pendiente de cierre")'),'Reparto provisional separado de ganancias confirmadas');
    await conexion.evaluar('document.querySelector("#cierreJornadaCuadrilla > summary").click();document.querySelector(".formBinCuadrilla [value=cerrar]").click()');
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && document.getElementById("cierreJornadaCuadrilla")?.open && document.querySelector(".formBinCuadrilla .alert-danger")'),'cierre sin confirmación sigue protegido');
    await conexion.evaluar('document.querySelector(".formBinCuadrilla [value=bin]").click()');
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && document.getElementById("binesCompletadosHoy")?.textContent==="1"'),'más un bin usa el formulario original');
    await conexion.evaluar('document.querySelector("#cierreJornadaCuadrilla > summary").click();document.getElementById("confirmarCierre").checked=true;document.querySelector(".formBinCuadrilla [value=cerrar]").click()');
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && Boolean(document.querySelector(".formBinCuadrilla [value=bin]")?.disabled)'),'cierre confirmado conserva bloqueo');
    await sinDesbordamiento('bines compactos oscuros'); await captura('planillera-bines-oscuro-390');
    console.log('OK UI Planillera: 320/360/390/768/1440, claro/oscuro y contraste, QR prioritario, manual accesible, pendientes compactos, soporte protegido, respaldo intacto, sincronización automática y cierre confirmado de bines.');
    console.log('Capturas locales: '+carpeta);
}

async function comprobarServidorReal() {
    // Solo GET públicos y la redirección anónima. No iniciar sesión ni enviar formularios.
    await ir('/accounts/login/');
    const datos = await conexion.evaluar(`(async () => {
        const r=await fetch('/static/administracion/js/gestion_cuadrillas.js?v=modal-4',{cache:'no-store'});
        const texto=await r.text();
        const privada=await fetch('/cuadrillas/',{cache:'no-store'});
        return {estado:r.status,tipo:r.headers.get('Content-Type'),modal:texto.includes('enlace.dataset.editarUrl'),
            bootstrap:typeof window.bootstrap?.Modal?.getOrCreateInstance==='function',
            protegida:new URL(privada.url).pathname==='/accounts/login/'};
    })()`);
    assert.strictEqual(datos.estado, 200);
    assert.ok(datos.tipo.includes('javascript') && datos.modal && datos.bootstrap && datos.protegida);
    console.log('OK Django real 127.0.0.1:8000: estático actualizado 200, MIME JavaScript, Bootstrap y ruta protegida. Solo lecturas anónimas; sin acceso al panel privado ni escrituras.');
}

async function probarCacheCuadrillas() {
    const http = require('http');
    let antiguas = 0, actuales = 0;
    let plantillaAnterior = true;
    const errores = [];
    conexion.alEvento = datos => { if (datos.method === 'Runtime.exceptionThrown') errores.push(datos.params.exceptionDetails.text); };
    await conexion.enviar('Runtime.enable');
    proxyPWA = http.createServer(async (peticion, respuesta) => {
        try {
            if (peticion.url === '/static/administracion/js/gestion_cuadrillas.js') {
                antiguas++;
                respuesta.writeHead(200, {'Content-Type':'application/javascript','Cache-Control':'public, max-age=31536000'});
                // Versión previa al modal: buscaba el aviso por id e ignoraba los botones.
                respuesta.end(`window.__jsCuadrillasAntiguo=true;
                    document.addEventListener('DOMContentLoaded',function(){
                        const formulario=document.getElementById('formCuadrilla');if(!formulario)return;
                        const cuartel=document.getElementById('id_cuartel');
                        const filas=Array.from(formulario.querySelectorAll('.candidatoCuadrilla'));
                        function filtrar(){let visibles=0;filas.forEach(fila=>{
                            const disponible=Boolean(cuartel.value&&fila.dataset.cuartel===cuartel.value);
                            const casilla=fila.querySelector('input');fila.hidden=!disponible;casilla.disabled=!disponible;
                            if(!disponible)casilla.checked=false;if(disponible)visibles++;
                        });document.getElementById('sinCandidatosCuadrilla').hidden=visibles>0;}
                        cuartel.addEventListener('change',filtrar);filtrar();
                    });`);
                return;
            }
            if (peticion.url === '/static/administracion/js/gestion_cuadrillas.js?v=modal-4') actuales++;
            const cuerpo=[]; for await (const parte of peticion) cuerpo.push(parte);
            const cabeceras={...peticion.headers}; delete cabeceras.connection;
            const destino=await fetch(origenFicticio+peticion.url,{method:peticion.method,headers:cabeceras,
                body:['GET','HEAD'].includes(peticion.method)?undefined:Buffer.concat(cuerpo),redirect:'manual'});
            respuesta.statusCode=destino.status;
            for(const [nombre,valor] of destino.headers) if(!['content-length','content-encoding','connection','set-cookie'].includes(nombre)) respuesta.setHeader(nombre,valor);
            const cookies=destino.headers.getSetCookie(); if(cookies.length) respuesta.setHeader('set-cookie',cookies);
            let contenido=Buffer.from(await destino.arrayBuffer());
            if (plantillaAnterior && peticion.method==='GET' && peticion.url.startsWith('/cuadrillas/')) {
                // Reproducir el HTML anterior: enlace navegable y la misma URL del archivo.
                contenido=Buffer.from(contenido.toString()
                    .replace('gestion_cuadrillas.js?v=modal-4','gestion_cuadrillas.js')
                    .replace(/<button type="button"([^>]*\beditar-cuadrilla\b[^>]*)data-editar-url="([^"]+)"([^>]*)>([\s\S]*?)<\/button>/g,
                             '<a$1href="$2"$3>$4</a>'));
            }
            respuesta.end(contenido);
        } catch(error) { respuesta.writeHead(502); respuesta.end('Error local del ensayo de caché.'); }
    });
    await new Promise(resolve=>proxyPWA.listen(0,'127.0.0.1',resolve));
    origen='http://127.0.0.1:'+proxyPWA.address().port;
    await ir('/accounts/login/');
    await conexion.evaluar(`fetch('/static/administracion/js/gestion_cuadrillas.js',{cache:'force-cache'}).then(r=>r.text())`);
    assert.strictEqual(antiguas,1);
    await entrar('88888888-8'); await ir('/cuadrillas/');
    assert.ok(await conexion.evaluar('Boolean(window.__jsCuadrillasAntiguo)'));
    await conexion.evaluar('document.querySelector(".editar-cuadrilla").click()');
    await esperar(()=>conexion.evaluar('location.pathname.endsWith("/editar/") && document.readyState==="complete"'),'reproducir navegación del enlace con JavaScript antiguo');
    assert.ok(await conexion.evaluar('!document.getElementById("modalEditarCuadrilla").classList.contains("show")'));
    assert.ok(errores.length>0,'La versión antigua falla antes de iniciar el modal');
    console.log('Fallo reproducido: JavaScript anterior en caché, excepción al inicializar y enlace que navega sin abrir modal.');
    plantillaAnterior=false;
    errores.length=0;
    await probarGestionCuadrillas();
    assert.ok(actuales > 0 && antiguas === 1, 'La URL nueva evita utilizar el JS anterior en caché');
    assert.strictEqual(await conexion.evaluar('Boolean(window.__jsCuadrillasAntiguo)'),false);
    assert.deepStrictEqual(errores,[], 'Sin excepciones JavaScript en el recorrido normal');
    // Simular una dependencia que no estuvo disponible al iniciar, sin tocar el CDN.
    const inyeccion=await conexion.enviar('Page.addScriptToEvaluateOnNewDocument',{source:`let bootstrapPrueba;Object.defineProperty(window,'bootstrap',{configurable:true,get(){return window.__permitirBootstrap?bootstrapPrueba:undefined;},set(valor){bootstrapPrueba=valor;}});`});
    await conexion.enviar('Page.navigate',{url:origen+'/cuadrillas/'});
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && document.getElementById("modalEditarCuadrilla")?.dataset.inicializado==="true" && !window.bootstrap'),'inicio del gestor sin Bootstrap');
    await conexion.evaluar('window.__sinNavegar=true;document.querySelector(".editar-cuadrilla").click()');
    assert.ok(await conexion.evaluar('window.__sinNavegar && !document.getElementById("errorCuadrillas").hidden'));
    await conexion.evaluar('window.__permitirBootstrap=true;document.querySelector(".editar-cuadrilla").click()');
    await esperar(()=>conexion.evaluar('document.getElementById("modalEditarCuadrilla").classList.contains("show") && Boolean(document.getElementById("formEditarCuadrilla"))'),'recuperación al estar disponible Bootstrap');
    await conexion.enviar('Page.removeScriptToEvaluateOnNewDocument',{identifier:inyeccion.identifier});
    console.log('OK Django con configuración real y SQLite: caché anterior, apertura, edición, cancelación, errores, guardado, borrador independiente y aviso por dependencia ausente. Atlas bloqueado.');
}

async function probarGestionCuadrillas() {
    let origenAislado = origenFicticio;
    if (process.argv.includes('--django-real-cuadrillas')) {
        assert.ok(proxyPWA?.listening && servidor?.exitCode === null, 'Proxy y servidor ficticio propios en ejecución');
        const direccion = proxyPWA.address();
        assert.strictEqual(direccion.address, '127.0.0.1', 'Proxy enlazado exclusivamente a localhost');
        origenAislado = 'http://127.0.0.1:' + direccion.port;
    }
    assert.strictEqual(origen,origenAislado,'Solo servidor ficticio aislado o su proxy de caché');
    await tamano(390); await entrar('88888888-8'); await ir('/cuadrillas/');
    // La demo asigna sus trabajadores a cuadrillas: preparar uno libre sin alterar esas asignaciones.
    await conexion.evaluar(`(async()=>{
        const f=document.getElementById('formCuadrilla');
        const cuartel=Array.from(f.querySelector('[name=cuartel]').options).find(o=>o.textContent.includes('Cuartel KG')).value;
        const r=await fetch('/registros/',{method:'POST',body:new URLSearchParams({
            csrfmiddlewaretoken:f.querySelector('[name=csrfmiddlewaretoken]').value,rut:'17171717-5',
            nombre:'Integrante disponible',apellido:'Solo prueba local',password:'Rama-Verde-947!Z',
            cargo:'Temporero/a',cuartel_id:cuartel})});
        if(!r.ok){
            const pagina=new DOMParser().parseFromString(await r.text(),'text/html');
            const motivo=pagina.querySelector('#modalNuevoTrabajador [role="alert"]')?.textContent.trim();
            throw new Error('No se pudo preparar el integrante ficticio (HTTP '+r.status+'): '+(motivo||'sin detalle de validación'));
        }
    })()`);
    await ir('/cuadrillas/');
    assert.ok(await conexion.evaluar('document.getElementById("formCuadrilla").textContent.includes("Integrante disponible")'),'Integrante ficticio libre presente');
    await conexion.evaluar(`document.querySelector('#formCuadrilla [name="nombre"]').value='Borrador de nueva cuadrilla';window.__sinRecargarCuadrillas=true;`);
    const creacion = () => conexion.evaluar('Array.from(new FormData(document.getElementById("formCuadrilla")).entries())');
    const borrador = await creacion();
    const solicitudesCuadrilla=[];
    conexion.alEvento=e=>{
        if(e.method==='Network.requestWillBeSent' && /\/cuadrillas\/(?:[^/]+\/editar\/)?$/.test(new URL(e.params.request.url).pathname))
            solicitudesCuadrilla.push({metodo:e.params.request.method,ruta:new URL(e.params.request.url).pathname});
    };
    await conexion.enviar('Emulation.setFocusEmulationEnabled',{enabled:true});
    const abrir = async (nombre, teclado=false) => {
        const anteriores=solicitudesCuadrilla.filter(s=>s.metodo==='GET').length;
        await conexion.evaluar(`window.__modalCuadrillaVisible=false;document.getElementById('modalEditarCuadrilla').addEventListener('shown.bs.modal',()=>{window.__modalCuadrillaVisible=true;},{once:true});`);
        await conexion.evaluar(`window.__abrirCuadrilla=Array.from(document.querySelectorAll('#listaCuadrillas .card')).find(c=>c.querySelector('h3').textContent.trim()===${JSON.stringify(nombre)}).querySelector('.editar-cuadrilla');window.__abrirCuadrilla.focus();`);
        if(teclado){
            await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',text:'\r',windowsVirtualKeyCode:13});
            await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
        }else await conexion.evaluar('window.__abrirCuadrilla.click();window.__abrirCuadrilla.click()');
        await esperar(() => conexion.evaluar(`window.__modalCuadrillaVisible && document.querySelector('#formEditarCuadrilla [name="nombre"]')?.value===${JSON.stringify(nombre)}`), 'modal precargado: ' + nombre);
        assert.strictEqual(solicitudesCuadrilla.filter(s=>s.metodo==='GET').length-anteriores,1,'Una sola carga ante doble clic o Enter');
    };
    await abrir('Individual por capachos');
    assert.ok(await conexion.evaluar(`['nombre','cuartel','modalidad_pago','planillera','jefe','trabajadores'].every(n=>document.querySelector('#formEditarCuadrilla [name="'+n+'"]'))`));
    assert.ok(await conexion.evaluar(`document.querySelectorAll('#formEditarCuadrilla [name="trabajadores"]:checked').length===1`));
    assert.ok(await conexion.evaluar(`(() => {const ids=Array.from(document.querySelectorAll('[id]')).map(el=>el.id);return new Set(ids).size===ids.length;})()`), 'Identificadores de formularios independientes');
    for (const ancho of [320, 390, 768, 1440]) {
        await tamano(ancho);
        for(const tema of ['light','dark']){
            if(await conexion.evaluar('document.documentElement.dataset.bsTheme')!==tema)await conexion.evaluar('document.querySelector("[data-tema-toggle]").click()');
            await sinDesbordamiento('modal cuadrilla ' + ancho+' '+tema);
            if (ancho === 390 || ancho === 1440) await captura('modal-cuadrilla-' + ancho+(tema==='dark'?'-dark':''));
        }
    }
    await conexion.evaluar(`(() => {const m=document.querySelector('#formEditarCuadrilla [name="modalidad_pago"]');m.value='COLECTIVO_BIN';m.dispatchEvent(new Event('change'));})()`);
    assert.ok(await conexion.evaluar(`!document.querySelector('#formEditarCuadrilla .avisoModalidad').hidden && !document.querySelector('#formEditarCuadrilla [name="modalidad_pago"]').checkValidity()`), 'Advertencia antes de guardar modalidad incompatible');
    await conexion.evaluar(`(() => {const f=document.getElementById('formEditarCuadrilla');f.querySelector('[name="modalidad_pago"]').value='INDIVIDUAL';f.querySelector('[name="modalidad_pago"]').dispatchEvent(new Event('change'));f.querySelector('[name="nombre"]').value='Individual editada en modal';const jefe=f.querySelector('[name="jefe"]');jefe.value=Array.from(jefe.options).find(o=>o.textContent.includes('Otro jefe ficticio')).value;f.requestSubmit();f.requestSubmit();})()`);
    await esperar(() => conexion.evaluar(`!document.getElementById('modalEditarCuadrilla').classList.contains('show') && document.getElementById('listaCuadrillas').textContent.includes('Individual editada en modal') && !document.querySelector('.modal-backdrop')`), 'guardado, tarjeta actualizada y modal cerrado');
    assert.deepStrictEqual(await creacion(), borrador, 'Guardar conserva el formulario de creación');
    assert.strictEqual(solicitudesCuadrilla.filter(s=>s.metodo==='POST').length,1,'Doble envio edita una sola vez');
    assert.ok(await conexion.evaluar('window.__sinRecargarCuadrillas'), 'Guardar no recarga la página');
    // La tarjeta es resumida; los responsables se consultan en el detalle actual.
    await conexion.evaluar(`window.__detalleCuadrillaVisible=false;document.getElementById('modalDetalleCuadrilla').addEventListener('shown.bs.modal',()=>{window.__detalleCuadrillaVisible=true;},{once:true});Array.from(document.querySelectorAll('#listaCuadrillas .card')).find(c=>c.textContent.includes('Individual editada en modal')).querySelector('[data-detalle-cuadrilla]').click()`);
    await esperar(() => conexion.evaluar('window.__detalleCuadrillaVisible && document.getElementById("modalDetalleCuadrilla").classList.contains("show")'), 'detalle de la tarjeta actualizada');
    assert.strictEqual(await conexion.evaluar('document.getElementById("tituloDetalleCuadrilla").textContent'), 'Individual editada en modal');
    assert.ok(await conexion.evaluar(`document.querySelector('#modalDetalleCuadrilla [aria-label="Responsables"]').textContent.includes('Otro jefe ficticio')`));
    await conexion.evaluar('document.querySelector("#modalDetalleCuadrilla [data-bs-dismiss=modal]").click()');
    await esperar(() => conexion.evaluar('!document.querySelector(".modal-backdrop")'), 'cerrar detalle actualizado');
    await abrir('Individual editada en modal');
    assert.ok(await conexion.evaluar(`document.querySelector('#formEditarCuadrilla [name="jefe"] option:checked').textContent.includes('Otro jefe ficticio')`));
    await conexion.evaluar(`document.querySelector('#formEditarCuadrilla [data-bs-dismiss="modal"]').click()`);
    await esperar(() => conexion.evaluar('!document.querySelector(".modal-backdrop")'), 'cancelar edición');
    // Apertura y confirmacion reales con teclado, conservando el mismo borrador.
    await abrir('Individual editada en modal',true);
    await conexion.evaluar("document.querySelector('#formEditarCuadrilla [name=nombre]').focus()");
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',text:'\r',windowsVirtualKeyCode:13});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    await esperar(()=>conexion.evaluar("!document.getElementById('modalEditarCuadrilla').classList.contains('show')&&!document.querySelector('.modal-backdrop')"),'Enter confirma edicion');
    assert.strictEqual(solicitudesCuadrilla.filter(s=>s.metodo==='POST').length,2,'Enter confirma solo su operacion');
    assert.deepStrictEqual(await creacion(),borrador,'Enter conserva el alta independiente');
    await abrir('Cuadrilla de demostración');
    await conexion.evaluar(`(() => {const f=document.getElementById('formEditarCuadrilla');f.querySelector('[name="modalidad_pago"]').value='INDIVIDUAL';f.querySelector('[name="modalidad_pago"]').dispatchEvent(new Event('change'));f.requestSubmit();})()`);
    await esperar(() => conexion.evaluar(`document.querySelector('#formEditarCuadrilla')?.textContent.includes('La jornada de hoy ya tiene registros')`), 'validación del servidor preserva modalidad con actividad');
    assert.ok(await conexion.evaluar('document.getElementById("modalEditarCuadrilla").classList.contains("show")'));
    assert.deepStrictEqual(await creacion(), borrador, 'El error del modal conserva la creación');
    await conexion.evaluar(`document.querySelector('#formEditarCuadrilla [data-bs-dismiss="modal"]').click()`);
    await esperar(() => conexion.evaluar('!document.querySelector(".modal-backdrop")'), 'cerrar tras error');
    // El borrador sigue siendo un alta normal, también después de editar y cancelar.
    await conexion.evaluar(`(() => {const f=document.getElementById('formCuadrilla');const c=f.querySelector('[name="cuartel"]');c.value=Array.from(c.options).find(o=>o.textContent.includes('Cuartel KG')).value;c.dispatchEvent(new Event('change'));f.querySelector('[name="planillera"]').selectedIndex=1;f.querySelector('[name="trabajadores"]:not(:disabled)').checked=true;f.requestSubmit();})()`);
    await esperar(() => conexion.evaluar(`document.readyState==='complete' && !window.__sinRecargarCuadrillas && document.getElementById('listaCuadrillas')?.textContent.includes('Borrador de nueva cuadrilla')`), 'crear una cuadrilla desde el borrador conservado');
    assert.strictEqual(await conexion.evaluar('document.querySelector("#formCuadrilla [name=nombre]").value'), '');
    console.log('OK gestión: creación independiente y funcional, modal precargado, guardado sin recarga, tarjeta y jefe actualizados, cancelar, avisos antes de guardar, errores del servidor y 320/390/768/1440 px.');
    conexion.alEvento=null;
    console.log('OK adicional: GET unico con doble clic/Enter, POST unico con doble envio y edicion por teclado; ambos temas.');
    console.log('Capturas locales: ' + carpeta);
}

async function probarJefeCuadrilla() {
    await tamano(390); await entrar('12121212-9');
    await esperar(() => conexion.evaluar('location.pathname === "/jefe-cuadrilla/" && Boolean(document.getElementById("cuadrillaJefe"))'), 'panel del jefe después del login');
    const nombres = await conexion.evaluar('Array.from(document.getElementById("cuadrillaJefe").options).map(o=>o.textContent)');
    assert.deepStrictEqual(nombres, ['Cuadrilla de demostración', 'Individual por capachos']);
    assert.ok(await conexion.evaluar('document.getElementById("tituloIntegrantesJefe").textContent.includes("(2)") && document.getElementById("tituloEntregasJefe").parentElement.textContent.includes("Aporte colectivo")'));
    for (const ancho of [320, 390, 768, 1440]) {
        await tamano(ancho); await sinDesbordamiento('jefe ' + ancho);
        for (const seccion of ['integrantes','registros','resumen']) {
            const selector=ancho<992 ? '.nav.d-lg-none' : '.secciones-navbar';
            await conexion.evaluar(`document.querySelector(${JSON.stringify(selector+' [data-panel-enlace="'+seccion+'"]')}).click()`);
            assert.ok(await conexion.evaluar(`Array.from(document.querySelectorAll('[data-panel]:not([hidden])')).every(p=>p.dataset.panel===${JSON.stringify(seccion)})`));
            assert.strictEqual(await conexion.evaluar('document.querySelector("[name=seccion]").value'),seccion);
        }
        if (ancho === 390 || ancho === 1440) await captura('jefe-' + ancho);
    }
    await tamano(390);
    await conexion.evaluar(`document.querySelector('.navegacion-movil [data-bs-target="#menuCuenta"]').click()`);
    await esperar(() => conexion.evaluar('document.getElementById("menuCuenta").classList.contains("show")'), 'opciones del jefe');
    const enlaces = await conexion.evaluar('Array.from(document.querySelectorAll("#menuCuenta nav a")).map(el=>el.textContent.trim())');
    assert.deepStrictEqual(enlaces, ['Resumen','Integrantes','Registros']);
    assert.ok(await conexion.evaluar('document.querySelector("#menuCuenta form").method === "post" && Boolean(document.querySelector("#menuCuenta [name=csrfmiddlewaretoken]"))'));
    await conexion.evaluar('bootstrap.Offcanvas.getInstance(document.getElementById("menuCuenta")).hide()');
    await pausa(350);
    await conexion.evaluar(`document.getElementById('cuadrillaJefe').selectedIndex=1;document.getElementById('cuadrillaJefe').form.requestSubmit();`);
    await esperar(() => conexion.evaluar('document.readyState === "complete" && document.getElementById("tituloCuadrillaJefe")?.textContent === "Individual por capachos"'), 'consulta de la segunda cuadrilla');
    assert.ok(await conexion.evaluar('document.getElementById("tituloIntegrantesJefe").textContent.includes("(1)") && document.getElementById("tituloEntregasJefe").parentElement.textContent.includes("Entrega individual")'));
    const bloqueos = await conexion.evaluar(`(async()=>{return await Promise.all(['/cuadrillas/','/planillera/','/jefe-cuadrilla/?cuadrilla='+crypto.randomUUID()].map(async ruta=>(await fetch(ruta)).status));})()`);
    assert.deepStrictEqual(bloqueos, [403,403,404]);
    await entrar('88888888-8'); await ir('/cuadrillas/');
    assert.ok(await conexion.evaluar('Boolean(document.getElementById("id_jefe")) && !document.getElementById("id_jefe").disabled'));
    await tamano(390); await sinDesbordamiento('administración con selector de jefe');
    await entrar('11111111-1');
    assert.strictEqual(await conexion.evaluar('location.pathname'), '/planillera/');
    console.log('OK jefe: login propio, dos cuadrillas autorizadas, integrantes, entregas individuales/colectivas, filtros, 320/390/768/1440 px, menú sin privilegios adicionales, 403/404 y selector administrativo.');
    console.log('Capturas locales: ' + carpeta);
}

async function probarUXGlobal(soloJornada = false) {
    // Mismo Django, plantillas y service worker; solo SQLite ficticio y perfil efímero.
    const datosLocales = almacen => conexion.evaluar(`new Promise((resolve,reject)=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onerror=reject;r.onsuccess=()=>{const db=r.result,q=db.transaction(${JSON.stringify(almacen)}).objectStore(${JSON.stringify(almacen)}).getAll();q.onsuccess=()=>{db.close();resolve(q.result);};};})`);
    await conexion.enviar('Emulation.setEmulatedMedia', {features: [{name:'prefers-color-scheme', value:'dark'}]});
    await ir('/accounts/login/');
    assert.strictEqual(await conexion.evaluar('document.documentElement.dataset.bsTheme'), 'dark');
    await conexion.evaluar('document.querySelector("[data-tema-toggle]").click()');
    assert.strictEqual(await conexion.evaluar('localStorage.getItem("agrokodit-tema")'), 'light');
    await ir('/accounts/login/');
    assert.strictEqual(await conexion.evaluar('document.documentElement.dataset.bsTheme'), 'light', 'La preferencia explícita vence al sistema');
    for (const [rol, cuenta, rutas] of (soloJornada ? [] : [
        ['administrador','88888888-8',['/','/cuadrillas/','/trabajadores/']],
        ['jefe','12121212-9',['/jefe-cuadrilla/']],
        ['rrhh','15151515-0',['/recursos-humanos/']],
        ['temporero','22222222-2',['/','/mi-qr/']],
        ['planillera','11111111-1',['/planillera/']],
    ])) {
        await entrar(cuenta, rol === 'planillera');
        for (const ruta of rutas) {
            await ir(ruta);
            for (const tema of ['light','dark']) {
                if (await conexion.evaluar('document.documentElement.dataset.bsTheme') !== tema) await conexion.evaluar('document.querySelector("[data-tema-toggle]").click()');
                assert.strictEqual(await conexion.evaluar('document.querySelector("[data-tema-toggle]").getAttribute("aria-checked")'), String(tema === 'dark'));
                for (const ancho of [320,390,1440]) {
                    await tamano(ancho); await sinDesbordamiento(rol+' '+ruta+' '+tema+' '+ancho);
                    const colores = await conexion.evaluar('({fondo:getComputedStyle(document.body).backgroundColor, tarjeta:document.querySelector(".card") && getComputedStyle(document.querySelector(".card")).backgroundColor})');
                    assert.strictEqual(colores.fondo, tema === 'dark' ? 'rgb(17, 27, 22)' : 'rgb(243, 246, 244)');
                    if (colores.tarjeta) assert.strictEqual(colores.tarjeta, tema === 'dark' ? 'rgb(28, 43, 35)' : 'rgb(255, 255, 255)');
                    if (ancho===390 && ruta===rutas[0]) await captura('ux-'+rol+'-'+tema);
                }
            }
            await ir(ruta);
            assert.strictEqual(await conexion.evaluar('document.documentElement.dataset.bsTheme'), 'dark');
        }
        if (rol === 'temporero') {
            assert.ok(await conexion.evaluar('Boolean(document.querySelector("#miCodigoQR svg"))'));
            assert.strictEqual(await conexion.evaluar('getComputedStyle(document.getElementById("miCodigoQR")).backgroundColor'), 'rgb(255, 255, 255)');
        }
    }
    if (soloJornada) {
        await entrar('11111111-1', true);
        await conexion.evaluar('document.querySelector("[data-tema-toggle]").click()');
    }
    await tamano(390);
    await esperar(()=>conexion.evaluar('document.getElementById("preparacionVisible").textContent==="Listo para trabajar sin conexión"'),'datos automáticos autorizados',60000);
    const inicial = (await datosLocales('jornadas'))[0];
    const revisionesIniciales = (fallosOffline.preparaciones || []).length;
    await ir('/planillera/');
    await esperar(()=>fallosOffline.preparaciones.length>revisionesIniciales,'reapertura comprueba asignaciones automáticamente',60000);
    assert.ok(fallosOffline.preparaciones.at(-1).sinCambios,'Sin descargar otro catálogo cuando sigue autorizado');
    assert.deepStrictEqual((await datosLocales('jornadas'))[0],inicial,'La comprobación conserva datos, firma y vencimiento');
    await tamano(1440);
    assert.deepStrictEqual(await conexion.evaluar('Array.from(document.querySelectorAll(".secciones-navbar [data-seccion]")).map(b=>b.textContent.trim())'),['Entregas','Bines']);
    await conexion.evaluar('document.querySelector(".secciones-navbar [data-seccion=cuadrillas]").click()');
    assert.ok(await conexion.evaluar('document.getElementById("cuadrillas-panel").classList.contains("active") && getComputedStyle(document.querySelector(".planillera-tabs")).display==="none"'));
    await conexion.evaluar('document.querySelector(".secciones-navbar [data-seccion=entregas]").click()');
    await tamano(390);
    assert.ok(await conexion.evaluar('!document.getElementById("menuPlanillera").classList.contains("show") && document.getElementById("soporteJornada").hidden'));
    assert.strictEqual(await conexion.evaluar('document.getElementById("prepararJornada").textContent'), 'Actualizar datos');
    assert.ok(await conexion.evaluar('!Array.from(document.querySelectorAll("#opcionesJornada a")).some(a=>a.textContent.includes("Iniciar sesión"))'));
    await conexion.evaluar('document.querySelector("[data-seccion=cuadrillas]").click()');
    await esperar(()=>conexion.evaluar('document.getElementById("cuadrillas-panel").classList.contains("active")'),'acceso inferior Bines');
    await conexion.evaluar('document.querySelector("[data-seccion=entregas]").click();document.querySelector("#entregasPendientes > summary").click()');
    assert.deepStrictEqual(await conexion.evaluar('Array.from(document.querySelectorAll(".navegacion-inferior [data-seccion]")).map(b=>b.textContent.trim())'),['Entregas','Bines']);
    assert.ok(await conexion.evaluar('document.getElementById("entregasPendientes").open && document.getElementById("entregas-panel").classList.contains("active")'));
    await conexion.evaluar(`document.querySelector('.navegacion-movil [data-bs-target="#menuPlanillera"]').click()`);
    await esperar(()=>conexion.evaluar('document.getElementById("menuPlanillera").classList.contains("show")'),'opciones secundarias');
    assert.ok(await conexion.evaluar('document.getElementById("opcionesJornada").open'));
    assert.ok(await conexion.evaluar('!document.getElementById("recuperacionJornada").open && document.getElementById("prepararJornada").getBoundingClientRect().height===0'));
    await conexion.evaluar('document.querySelector("#recuperacionJornada > summary").click()');
    assert.ok(await conexion.evaluar('document.getElementById("prepararJornada").getBoundingClientRect().height>0'));
    await conexion.evaluar('bootstrap.Offcanvas.getInstance(document.getElementById("menuPlanillera")).hide()');
    await pausa(400);
    const paquete = (await datosLocales('jornadas'))[0];
    const trabajador = paquete.jornada.trabajadores[0];
    const red = async offline => {
        fallosOffline.sinRed=offline;
        await conexion.enviar('Network.emulateNetworkConditions',{offline,latency:0,downloadThroughput:-1,uploadThroughput:-1});
        await esperar(()=>conexion.evaluar(`navigator.onLine===${!offline}`),'estado de red');
    };
    // Comprobar al recuperar conexión; un fallo conserva el catálogo completo.
    fallosOffline.errorPreparacion=true;
    await red(true); await red(false);
    await esperar(()=>conexion.evaluar('document.getElementById("textoAvisoJornada").textContent.includes("No se pudieron actualizar los datos")'),'aviso sencillo de actualización fallida');
    assert.deepStrictEqual((await datosLocales('jornadas'))[0],inicial);
    const intentosFallidos=(fallosOffline.consultas||[]).filter(r=>r.endsWith('/preparar/')).length;
    await conexion.evaluar('for(let i=0;i<5;i++){window.dispatchEvent(new Event("online"));document.dispatchEvent(new Event("visibilitychange"));}');
    await pausa(400);
    assert.strictEqual((fallosOffline.consultas||[]).filter(r=>r.endsWith('/preparar/')).length,intentosFallidos,'Sin descargas repetidas por eventos consecutivos');
    fallosOffline.errorPreparacion=false;
    await conexion.evaluar('document.getElementById("prepararJornada").click()');
    await esperar(()=>fallosOffline.preparaciones.at(-1)?.sinCambios===false && (fallosOffline.consultas||[]).filter(r=>r.endsWith('/preparar/')).length>intentosFallidos,'recuperación manual disponible');
    await esperar(async()=>(await datosLocales('jornadas'))[0].jornada.desde!==inicial.jornada.desde,'guardar actualización manual');
    assert.strictEqual((await datosLocales('jornadas'))[0].jornada.hasta,inicial.jornada.hasta);
    // Si había un trabajador seleccionado, revisar al terminar, sin pisar el formulario.
    const antesOcupada=fallosOffline.preparaciones.length;
    await conexion.evaluar(`(()=>{const s=document.getElementById('id_trabajador');s.value='22222222-2';s.dispatchEvent(new Event('change'));window.__relojReal=Date.now;Date.now=()=>window.__relojReal()+61000;document.dispatchEvent(new Event('visibilitychange'));})()`);
    await pausa(200);
    assert.strictEqual(fallosOffline.preparaciones.length,antesOcupada);
    await conexion.evaluar(`(()=>{const s=document.getElementById('id_trabajador');s.value='';s.dispatchEvent(new Event('change'));})()`);
    await esperar(()=>fallosOffline.preparaciones.length>antesOcupada,'comprobación aplazada se completa al liberar formulario');
    assert.ok(fallosOffline.preparaciones.at(-1).sinCambios);
    await conexion.evaluar('Date.now=window.__relojReal');
    await red(true);
    await ir('/planillera/');
    await esperar(()=>conexion.evaluar('Boolean(document.querySelector(".navegacion-inferior")) && document.getElementById("id_trabajador").options.length>1'),'navegación y catálogo offline');
    assert.strictEqual(await conexion.evaluar('document.documentElement.dataset.bsTheme'), 'dark');
    await conexion.evaluar(`const s=document.getElementById('id_trabajador');s.value=${JSON.stringify(trabajador.qr)};s.dispatchEvent(new Event('change'));document.getElementById('formRegistroCosecha').requestSubmit();`);
    await esperar(async()=>(await datosLocales('pendientes')).length===1,'entrega offline conservada');
    const original = (await datosLocales('pendientes'))[0];
    await esperar(()=>conexion.evaluar('document.getElementById("contadorPendientes").textContent==="1"'),'contador en la tarjeta');
    fallosOffline.sesionInvalida=true;
    await conexion.enviar('Network.deleteCookies', {name:'sessionid', url:origen+'/'});
    await red(false);
    await esperar(()=>conexion.evaluar('location.pathname==="/accounts/login/" && document.readyState==="complete"'),'sesión inválida vuelve al login normal');
    assert.strictEqual((await datosLocales('pendientes'))[0].uuid, original.uuid, 'Redirigir no elimina pendientes');
    fallosOffline.sesionInvalida=false;
    await entrar('11111111-1',true);
    await esperar(async()=>(await datosLocales('pendientes')).length===0,'reautenticación y sincronización del UUID original',60000);
    assert.strictEqual(fallosOffline.acuses.filter(a=>a.confirmado===original.uuid).length,1);
    const antes = (fallosOffline.consultas||[]).filter(r=>r.endsWith('/sincronizar/')).length;
    await conexion.evaluar('document.dispatchEvent(new Event("visibilitychange"));window.dispatchEvent(new Event("online"));window.dispatchEvent(new Event("pageshow"))');
    await pausa(1500);
    assert.strictEqual((fallosOffline.consultas||[]).filter(r=>r.endsWith('/sincronizar/')).length,antes,'Sin sincronización vacía');
    const cache = await conexion.evaluar('(async()=>{const n=(await caches.keys()).filter(n=>/^agrokodit-publica-v\d+$/.test(n)).sort((a,b)=>Number(a.split("-v").pop())-Number(b.split("-v").pop())).at(-1);if(!n)throw Error("No hay cach? p?blico preparado");const c=await caches.open(n);return (await c.keys()).map(r=>r.url)})()');
    assert.ok(cache.some(r=>r.includes('/js/tema.js')) && cache.some(r=>r.includes('/js/navegacion.js')));
    assert.ok(cache.every(r=>r.includes('/static/') || r.includes('cdn.jsdelivr.net/') || /\/pwa\/(entregas|mi-qr)\/$/.test(r)));
    await conexion.evaluar(`const s=document.getElementById('id_trabajador');s.value='33333333-3';s.dispatchEvent(new Event('change'));document.getElementById('id_cantidad').value='7';`);
    const uuidManual = await conexion.evaluar('document.getElementById("id_entrega_uuid").value');
    fallosOffline.sesionInvalida=true;
    await conexion.enviar('Network.deleteCookies', {name:'sessionid', url:origen+'/'});
    // Permitir otra redirección: en uso real hubo una sesión válida entre ambas.
    await conexion.evaluar('sessionStorage.removeItem("agrokodit-login-jornada");document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(()=>conexion.evaluar('location.pathname==="/accounts/login/" && document.readyState==="complete"'),'borrador manual conservado antes del login');
    const metadatos = await datosLocales('meta');
    assert.ok(metadatos.some(v=>Array.isArray(v) && v.some(b=>b.uuid===uuidManual && b.cantidad==='7')));
    fallosOffline.sesionInvalida=false;
    await entrar('11111111-1',true);
    await esperar(()=>conexion.evaluar('document.getElementById("preparacionVisible").textContent==="Listo para trabajar sin conexión"'),'sesión para reintentar formulario manual');
    await conexion.evaluar(`const s=document.getElementById('id_trabajador');s.value='33333333-3';s.dispatchEvent(new Event('change'));`);
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_entrega_uuid").value'),uuidManual);
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_cantidad").value'),'7');
    await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
    await esperar(()=>fallosOffline.acusesNativos?.some(a=>a.confirmado===uuidManual),'mismo UUID manual confirmado sin duplicados');
    console.log((soloJornada ? 'OK jornada UX' : 'OK UX global: cinco roles, login, claro/oscuro persistente, 320/390/1440 px, QR legible') + ': navegación inferior, actualización automática sin ampliar 24 h, reapertura offline, sesión vencida conserva pendientes y borradores con sus UUID, sin duplicados, caché privado ni sincronización vacía.');
    console.log('Capturas locales: '+carpeta);
}

async function medirQR() {
    // Activación nativa con teclado; no debe enviar ni alterar la contraseña.
    await conexion.enviar('Emulation.setFocusEmulationEnabled',{enabled:true});
    await conexion.enviar('Page.bringToFront');
    await conexion.evaluar(`document.getElementById('id_password').value='Prueba-visual-local';window.__enviosOjo=0;document.getElementById('formLogin').addEventListener('submit',e=>{window.__enviosOjo++;e.preventDefault()});document.getElementById('mostrarPassword').focus()`);
    await conexion.evaluar('document.getElementById("mostrarPassword").click()');
    assert.strictEqual(await conexion.evaluar('document.getElementById("id_password").type'),'text','El botón debe funcionar también con clic');
    await conexion.evaluar('document.getElementById("mostrarPassword").click();window.__clicsOjo=0;document.getElementById("mostrarPassword").addEventListener("click",()=>window.__clicsOjo++)');
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r',unmodifiedText:'\r'});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    const ojo=await conexion.evaluar('({tipo:document.getElementById("id_password").type,presionado:document.getElementById("mostrarPassword").getAttribute("aria-pressed"),foco:document.activeElement.id,clics:window.__clicsOjo})');
    assert.ok(ojo.tipo==='text' && ojo.presionado==='true',JSON.stringify(ojo));
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:' ',code:'Space',windowsVirtualKeyCode:32,text:' ',unmodifiedText:' '});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:' ',code:'Space',windowsVirtualKeyCode:32});
    assert.ok(await conexion.evaluar('document.getElementById("id_password").type==="password" && document.getElementById("id_password").value==="Prueba-visual-local" && window.__enviosOjo===0'));
    const accesibilidad=await conexion.enviar('Accessibility.getFullAXTree');
    assert.ok(accesibilidad.nodes.some(n=>n.role?.value==='button' && n.name?.value==='Mostrar contraseña'));
    await conexion.enviar('Page.addScriptToEvaluateOnNewDocument', {source: `
        window.__primeraPinturaQR=null;
        window.__dibujosQR=0;
        new MutationObserver(cambios=>{
            for(const c of cambios) if(c.target.id==='miCodigoQR' && Array.from(c.addedNodes).some(n=>n.nodeName?.toLowerCase()==='svg')) window.__dibujosQR++;
            if(window.__primeraPinturaQR===null && document.querySelector('#miCodigoQR svg')) {
                requestAnimationFrame(()=>{if(window.__primeraPinturaQR===null) window.__primeraPinturaQR=performance.now();});
            }
        }).observe(document,{subtree:true,childList:true});
    `});
    await entrar('22222222-2', false, true);
    await esperar(()=>conexion.evaluar('Boolean(localStorage.getItem("agrokodit-mi-qr-v1"))'),'QR propio preparado',60000);
    const muestras=[];
    fallosOffline.demoraQR=2000;
    for(let vuelta=0;vuelta<2;vuelta++) {
        const consultas=fallosOffline.consultasQR||0, recursos=fallosOffline.recursosPublicos||0;
        await ir('/mi-qr/');
        await esperar(()=>conexion.evaluar('window.__primeraPinturaQR!==null'),'QR pintado',30000);
        await esperar(()=>conexion.evaluar('document.getElementById("estadoMiQR").textContent.includes("localmente")'),'preparación del QR',60000);
        muestras.push({qrVisibleMs:Math.round(await conexion.evaluar('window.__primeraPinturaQR')),consultasQR:(fallosOffline.consultasQR||0)-consultas,peticionesPublicas:(fallosOffline.recursosPublicos||0)-recursos});
        assert.ok(muestras.at(-1).qrVisibleMs<1200,'El QR no espera los 2000 ms de la API');
        assert.strictEqual(muestras.at(-1).consultasQR,1,'Una comprobación por documento');
        assert.strictEqual(muestras.at(-1).peticionesPublicas,0,'Sin repetir descargas offline');
        assert.strictEqual(await conexion.evaluar('window.__dibujosQR'),1,'No redibujar dos veces el mismo identificador');
    }
    console.log('Medición real Edge/SQLite; API con demora controlada de 2000 ms: '+JSON.stringify(muestras));
    fallosOffline.demoraQR=0;
    await ir('/');
    await esperar(()=>conexion.evaluar('document.getElementById("estadoMiQR").textContent.includes("localmente")'),'QR del panel listo');
    const consultas=fallosOffline.consultasQR;
    await conexion.evaluar('window.__documentoQR="sin-recarga"');
    for(const ancho of [320,390,768,1024,1440]) {
        await tamano(ancho);
        const tema = [390,1024].includes(ancho) ? 'dark' : 'light';
        if (await conexion.evaluar('document.documentElement.dataset.bsTheme') !== tema) await conexion.evaluar('document.querySelector("[data-tema-toggle]").click()');
        for(const seccion of ['qr','resumen']) {
            const selector=ancho<992 ? '.navegacion-inferior' : '.secciones-navbar';
            await conexion.evaluar(`document.querySelector(${JSON.stringify(selector+' [data-panel-enlace="'+seccion+'"]')}).click()`);
            const visibles=await conexion.evaluar('Array.from(document.querySelectorAll("[data-panel]:not([hidden])")).map(p=>p.dataset.panel)');
            assert.ok(visibles.length>0 && visibles.every(v=>v===seccion),'Solo la sección elegida');
            assert.strictEqual(await conexion.evaluar('window.__documentoQR'),'sin-recarga');
            if (seccion==='qr') assert.strictEqual(await conexion.evaluar('getComputedStyle(document.getElementById("miCodigoQR")).backgroundColor'),'rgb(255, 255, 255)');
            if (seccion==='resumen') assert.ok(await conexion.evaluar('document.querySelectorAll(".temporero-resumen article.card").length===4 && Array.from(document.querySelectorAll(".temporero-resumen article.card")).every(c=>c.getBoundingClientRect().height>0)'));
            if (seccion==='resumen') {
                const cifras=await conexion.evaluar('({hoy:document.getElementById("produccionHoy").innerText,ganancia:document.querySelector("#gananciaHoy .valor-ingreso").textContent,unidades:document.querySelectorAll("#produccionHoy [data-unidad]").length,tamano:parseFloat(getComputedStyle(document.querySelector(".titulo-indicador")).fontSize)})');
                assert.ok(cifras.hoy.includes('2 capachos') && cifras.hoy.includes('1 bin'));
                assert.strictEqual(cifras.unidades,2);
                assert.strictEqual(cifras.ganancia,'$20.000');
                assert.ok(cifras.tamano<17,'Títulos compactos incluso en celular');
            }
            await sinDesbordamiento('temporero '+seccion+' '+ancho);
            if(ancho===390 || ancho===1440)await captura('navegacion-temporero-'+seccion+'-'+ancho);
        }
    }
    assert.strictEqual(fallosOffline.consultasQR,consultas,'Cambiar de sección no vuelve a solicitar el QR');
    assert.ok(await conexion.evaluar('!document.querySelector("[data-panel-enlace=semana]") && !document.body.textContent.includes("Abrir mi QR en pantalla")'));
    await conexion.evaluar('document.querySelector(".secciones-navbar [data-panel-enlace=qr]").click();history.back()');
    await esperar(()=>conexion.evaluar('Array.from(document.querySelectorAll("[data-panel]:not([hidden])")).every(p=>p.dataset.panel==="resumen")'),'Atrás restaura la sección');
    fallosOffline.rechazarQR=true;
    await ir('/mi-qr/');
    await esperar(()=>conexion.evaluar('document.getElementById("estadoMiQR").textContent.includes("Inicia sesión") && !document.querySelector("#miCodigoQR svg")'),'403 retira QR local y visible');
    assert.strictEqual(await conexion.evaluar('localStorage.getItem("agrokodit-mi-qr-v1")'),null);
    console.log('OK rendimiento y navegación: QR único, consultas deduplicadas, 320/390/768/1024/1440, secciones sin recarga, Atrás y rechazo de permisos.');
}

async function abrirNuevoPredio() {
    await conexion.evaluar(`new Promise(resolve=>{
        const modal=document.getElementById('modalNuevoPredio');
        modal.addEventListener('shown.bs.modal',()=>resolve(true),{once:true});
        document.querySelector('[data-bs-target="#modalNuevoPredio"]').click();
    })`);
}

async function probarEnviosCreacion() {
    assert.strictEqual(origen,origenFicticio,'Solo SQLite ficticia');
    await entrar('15151515-0');
    await esperar(()=>conexion.evaluar('!!window.AgroEnvios'),'componente común cargado');
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    const estado=await conexion.evaluar(`(() => {
        const form=document.createElement('form');form.id='pruebaEnvioCompartido';form.dataset.envioCreacion='tradicional';form.dataset.revisarEnvio='/recursos-humanos/';
        form.innerHTML='<input name="entrega_uuid" value="11111111-1111-4111-8111-111111111111"><input name="dato" value="NO_GUARDAR_DATO"><button type="submit" name="accion" value="guardar">Guardar</button><button type="submit" name="accion" value="otra">Otra acción</button>';
        document.body.append(form);window.__formCreacion=form;
        const real=window.setTimeout;window.setTimeout=(fn,ms,...a)=>{if(ms===20000){window.__vencerEnvio=fn;return 0;}return real(fn,ms,...a);};
        const primero=form.dispatchEvent(new SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:form.querySelector('button')}));
        const segundo=form.dispatchEvent(new SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:form.querySelector('button')}));
        window.setTimeout=real;
        const carga=!!form.querySelector('.spinner-border')&&form.getAttribute('aria-busy')==='true';
        const data=Array.from(new FormData(form).entries());
        const privado=JSON.stringify(history.state).includes('NO_GUARDAR_DATO');
        const sinMovimiento=getComputedStyle(form.querySelector('.spinner-border')).animationName==='none';
        window.__vencerEnvio();
        const incierto=form.querySelector('[data-estado-envio]').textContent;
        const desbloqueado=!form.querySelector('button').disabled;
        const reenviar=form.dispatchEvent(new SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:form.querySelector('button')}));
        return {primero,segundo,carga,data,privado,sinMovimiento,incierto,desbloqueado,reenviar};
    })()`);
    assert.ok(estado.primero&&!estado.segundo&&estado.carga&&estado.desbloqueado&&!estado.reenviar);
    assert.ok(estado.data.some(([k,v])=>k==='accion'&&v==='guardar'));
    assert.ok(estado.data.some(([k,v])=>k==='dato'&&v==='NO_GUARDAR_DATO'));
    assert.strictEqual(estado.privado,false,'No almacenar datos del formulario en history.state');
    assert.strictEqual(estado.sinMovimiento,true,'Respetar movimiento reducido');
    assert.ok(estado.incierto.includes('No se pudo confirmar'),'Aviso de resultado incierto');
    await ir('/recursos-humanos/');
    await conexion.evaluar("document.querySelector('[data-bs-target=\"#modalNuevoTrabajador\"]').click()");
    await esperar(()=>conexion.evaluar("document.getElementById('modalNuevoTrabajador').classList.contains('show')"),'modal de alta');
    await conexion.evaluar(`(() => {const f=document.querySelector('#modalNuevoTrabajador form');f.querySelector('[name=nombre]').value='';f.requestSubmit();})()`);
    assert.ok(await conexion.evaluar("!document.querySelector('#modalNuevoTrabajador button[type=submit]').disabled"));
    let posts=0;
    conexion.alEvento=e=>{if(e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST'&&new URL(e.params.request.url).pathname==='/registros/')posts++;};
    await conexion.evaluar(`(() => {const f=document.querySelector('#modalNuevoTrabajador form');
        f.querySelector('[name=rut]').value='17.171.717-5';f.querySelector('[name=nombre]').value='Alta doble ficticia';f.querySelector('[name=apellido]').value='Ensayo';f.querySelector('[name=password]').value='Solo-Ensayo-Envios-2026!';
        f.requestSubmit(f.querySelector('button[type=submit]'));f.requestSubmit();})()`);
    await esperar(()=>conexion.evaluar("document.readyState==='complete'&&document.body.textContent.includes('✓ Creado: Trabajador y cuenta')"),'confirmación del alta por Django');
    assert.strictEqual(posts,1,'Un solo POST ante doble envío');conexion.alEvento=null;
    assert.strictEqual(await conexion.evaluar("Array.from(document.querySelectorAll('.personal-tarjeta .card-title')).filter(n=>n.textContent.includes('Alta doble ficticia')).length"),1);
    const anterior=(await conexion.enviar('Page.getNavigationHistory')).currentIndex;
    const historial=await conexion.enviar('Page.getNavigationHistory');
    await conexion.enviar('Page.navigateToHistoryEntry',{entryId:historial.entries[anterior-1].id});
    await esperar(()=>conexion.evaluar("document.readyState==='complete'&&!!document.querySelector('#modalNuevoTrabajador form [data-estado-envio]')"),'volver a formulario enviado');
    assert.ok(await conexion.evaluar("!document.querySelector('#modalNuevoTrabajador button[type=submit]').disabled"));
    await entrar('88888888-8');await ir('/predios/');
    await conexion.enviar('Page.bringToFront');
    await conexion.enviar('Emulation.setFocusEmulationEnabled',{enabled:true});
    // Retener el callback real: show precede a la activacion del foco.
    // El orden se controla sin pausas ni depender de la duracion CSS.
    await conexion.evaluar(`(() => {
        const modal=document.getElementById('modalNuevoPredio');
        const instancia=bootstrap.Modal.getOrCreateInstance(modal), cola=instancia._queueCallback;
        window.__predioMostrado=false;window.__completarAperturaPredio=null;
        modal.addEventListener('shown.bs.modal',()=>{window.__predioMostrado=true;},{once:true});
        instancia._queueCallback=function(callback,elemento,animado){
            if(elemento===this._dialog) window.__completarAperturaPredio=()=>{this._queueCallback=cola;callback();};
            else cola.call(this,callback,elemento,animado);
        };
    })()`);
    let aperturaTerminada=false;
    const apertura=abrirNuevoPredio().then(()=>{aperturaTerminada=true;});
    await esperar(()=>conexion.evaluar("typeof window.__completarAperturaPredio==='function'"),'apertura retenida');
    assert.ok(await conexion.evaluar("document.getElementById('modalNuevoPredio').classList.contains('show')&&!window.__predioMostrado"),'show precede a shown.bs.modal');
    assert.strictEqual(aperturaTerminada,false,'No continuar antes de shown.bs.modal');
    await conexion.evaluar('window.__completarAperturaPredio()');await apertura;
    assert.ok(await conexion.evaluar('window.__predioMostrado'),'Apertura confirmada por Bootstrap');
    await conexion.evaluar(`new Promise(resolve=>{
        const modal=document.getElementById('modalNuevoPredio');
        modal.addEventListener('hidden.bs.modal',()=>resolve(true),{once:true});
        bootstrap.Modal.getInstance(modal).hide();
    })`);
    // Repetir el recorrido normal sin intervenir el callback de Bootstrap.
    await abrirNuevoPredio();
    let postsPredio=0;
    conexion.alEvento=e=>{if(e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST'&&new URL(e.params.request.url).pathname==='/predios/crear/')postsPredio++;};
    await conexion.evaluar("window.__invalidosPredio=0;document.querySelector('#modalNuevoPredio form').addEventListener('invalid',()=>window.__invalidosPredio++,true);document.querySelector('#modalNuevoPredio [name=ubicacion]').focus()");
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',text:'\r',unmodifiedText:'\r',windowsVirtualKeyCode:13});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    assert.ok(await conexion.evaluar("window.__invalidosPredio>0&&!document.querySelector('#modalNuevoPredio button[type=submit]').disabled"),'Enter invalido conserva validacion y controles');
    assert.strictEqual(postsPredio,0,'Enter invalido no envia');
    await conexion.evaluar("const f=document.querySelector('#modalNuevoPredio form');f.querySelector('[name=nombre]').value='Predio Enter ficticio';f.querySelector('[name=ubicacion]').value='Solo ensayo';f.querySelector('[name=ubicacion]').focus()");
    assert.ok(await conexion.evaluar("document.activeElement===document.querySelector('#modalNuevoPredio [name=ubicacion]')"),'Enter dirigido al campo despues de la apertura');
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',text:'\r',unmodifiedText:'\r',windowsVirtualKeyCode:13});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    await esperar(()=>conexion.evaluar("document.readyState==='complete'&&document.body.textContent.includes('✓ Creado: Predio registrado')"),'Enter confirma creación');
    assert.strictEqual(await conexion.evaluar("Array.from(document.querySelectorAll('.card-title')).filter(n=>n.textContent.includes('Predio Enter ficticio')).length"),1);
    assert.strictEqual(postsPredio,1,'Enter valido realiza un solo POST');
    await abrirNuevoPredio();
    await conexion.evaluar("window.__invalidosPredio=0;document.querySelector('#modalNuevoPredio form').addEventListener('invalid',()=>window.__invalidosPredio++,true);document.querySelector('#modalNuevoPredio button[type=submit]').click()");
    assert.ok(await conexion.evaluar("window.__invalidosPredio>0&&!document.querySelector('#modalNuevoPredio button[type=submit]').disabled"),'Clic invalido permite corregir');
    assert.strictEqual(postsPredio,1,'Clic invalido no envia');
    await conexion.evaluar("const f=document.querySelector('#modalNuevoPredio form');f.querySelector('[name=nombre]').value='Predio clic ficticio';f.querySelector('[name=ubicacion]').value='Solo ensayo';const boton=f.querySelector('button[type=submit]');boton.click();boton.click();f.requestSubmit()");
    await esperar(()=>conexion.evaluar("document.readyState==='complete'&&Array.from(document.querySelectorAll('.card-title')).some(n=>n.textContent.includes('Predio clic ficticio'))"),'clic confirma creacion');
    assert.ok(await conexion.evaluar("document.body.textContent.includes('\u2713 Creado: Predio registrado')"),'Confirmacion del servidor tras clic');
    assert.strictEqual(postsPredio,2,'Doble clic y requestSubmit no duplican el POST');
    assert.strictEqual(await conexion.evaluar("Array.from(document.querySelectorAll('.card-title')).filter(n=>n.textContent.includes('Predio clic ficticio')).length"),1);
    conexion.alEvento=null;
    for(const [tema,ancho] of [['light',1440],['dark',320]]){
        await tamano(ancho);if(await conexion.evaluar('document.documentElement.dataset.bsTheme')!==tema)await conexion.evaluar('document.querySelector("[data-tema-toggle]").click()');
        await sinDesbordamiento('creaciones '+tema);await captura('creacion-confirmada-'+tema+'-'+ancho);
    }
    // Fallo de red real del navegador; ningún POST alcanza Django. Volver con
    // Atrás restaura el estado incierto sin repetir ni fingir un fallo definitivo.
    await ir('/predios/');
    await conexion.evaluar("document.querySelector('[data-bs-target=\"#modalNuevoPredio\"]').click()");
    await esperar(()=>conexion.evaluar("document.getElementById('modalNuevoPredio').classList.contains('show')"),'predio antes de perder conexión');
    await conexion.evaluar("document.querySelector('#modalNuevoPredio [name=nombre]').value='Predio red ficticio';document.querySelector('#modalNuevoPredio [name=ubicacion]').value='No enviar sin conexión'");
    const historiaRed=await conexion.enviar('Page.getNavigationHistory'),volver=historiaRed.entries[historiaRed.currentIndex].id;
    let falloRed=false;
    conexion.alEvento=e=>{if(e.method==='Network.loadingFailed'&&e.params.errorText.includes('INTERNET_DISCONNECTED'))falloRed=true;};
    await conexion.enviar('Network.emulateNetworkConditions',{offline:true,latency:0,downloadThroughput:-1,uploadThroughput:-1});
    await conexion.evaluar("document.querySelector('#modalNuevoPredio form').requestSubmit()");
    await esperar(()=>falloRed,'error de red real');
    await conexion.enviar('Network.emulateNetworkConditions',{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});
    await conexion.enviar('Page.navigateToHistoryEntry',{entryId:volver});
    await esperar(()=>conexion.evaluar("document.readyState==='complete'&&!!document.querySelector('#modalNuevoPredio [data-estado-envio]')"),'recuperar formulario tras error de red');
    assert.ok(await conexion.evaluar("!document.querySelector('#modalNuevoPredio button[type=submit]').disabled && document.querySelector('#modalNuevoPredio [data-estado-envio]').textContent.includes('Revisa el listado')"));
    await ir('/predios/');
    assert.strictEqual(await conexion.evaluar("Array.from(document.querySelectorAll('.card-title')).filter(n=>n.textContent.includes('Predio red ficticio')).length"),0);
    conexion.alEvento=null;
    await ir('/cuarteles/');
    await conexion.evaluar("document.querySelector('[data-bs-target=\"#modalNuevoCuartel\"]').click()");
    await esperar(()=>conexion.evaluar("document.getElementById('modalNuevoCuartel').classList.contains('show')"),'crear cuartel de validación');
    await conexion.evaluar("const f=document.querySelector('#modalNuevoCuartel form');f.querySelector('[name=nombre]').value='Cuartel validar ficticio';f.querySelector('[name=huerto_id]').selectedIndex=1;f.querySelector('[name=hectareas]').value='-1';f.requestSubmit()");
    await esperar(()=>conexion.evaluar("document.readyState==='complete'&&document.getElementById('modalNuevoCuartel').classList.contains('show')&&!!document.querySelector('#modalNuevoCuartel .alert-danger')"),'error de servidor reabre y conserva el formulario');
    assert.ok(await conexion.evaluar("document.querySelector('#modalNuevoCuartel [name=hectareas]').value==='-1'&&!document.querySelector('#modalNuevoCuartel button[type=submit]').disabled"));
    await conexion.evaluar("document.querySelector('#modalNuevoCuartel [name=hectareas]').value='1.5';document.querySelector('#modalNuevoCuartel form').requestSubmit()");
    await esperar(()=>conexion.evaluar("document.readyState==='complete'&&document.body.textContent.includes('✓ Creado: Cuartel registrado')"),'corregir y reenviar tras validación del servidor');
    console.log('OK creaciones: validación, doble envío, Enter, submitter, timeout incierto, error de red real, Atrás sin repetición, confirmación real, movimiento reducido y temas. Solo SQLite ficticia.');
    console.log('Capturas: '+carpeta);
}

async function probarFiltrosRRHH() {
    assert.strictEqual(origen, origenFicticio, 'Filtros solo en SQLite aislada');
    await entrar('15151515-0');
    await ir('/recursos-humanos/');
    assert.ok(await conexion.evaluar('document.querySelectorAll(".personal-tarjeta").length>0'));
    const marca = 'filtro-' + Date.now();
    await conexion.evaluar(`window.__filtroPrevio=${JSON.stringify(marca)};document.getElementById('filtroAsignacionPersonal').value='pendientes'`);
    const envio = await conexion.evaluar('Object.fromEntries(new FormData(document.getElementById("filtrosPersonal")))');
    assert.deepStrictEqual(envio, {estado: 'todos', asignacion: 'pendientes'});
    await conexion.evaluar('document.querySelector("#filtrosPersonal button[type=submit]").click()');
    await esperar(()=>conexion.evaluar(`window.__filtroPrevio!==${JSON.stringify(marca)} && document.readyState==='complete'`),'envío nativo del filtro');
    const estado = await conexion.evaluar(`({consulta:location.search,seleccion:document.getElementById('filtroAsignacionPersonal').value,tarjetas:document.querySelectorAll('.personal-tarjeta').length})`);
    assert.ok(new URLSearchParams(estado.consulta).get('asignacion') === 'pendientes');
    assert.strictEqual(estado.seleccion, 'pendientes');
    assert.strictEqual(estado.tarjetas, 0);
    assert.ok(await conexion.evaluar('document.body.textContent.includes("No hay trabajadores pendientes de asignación")'));
    assert.ok(await conexion.evaluar('!document.querySelector("#filtroAsignacionPersonal option[value=pendientes]").disabled'));
    const limpiar = async () => {
        await conexion.evaluar("document.getElementById('limpiarFiltrosPersonal').click()");
        await esperar(()=>conexion.evaluar("location.search==='' && document.readyState==='complete' && document.querySelectorAll('.personal-tarjeta').length>0"),'limpiar filtros por enlace');
        assert.deepStrictEqual(await conexion.evaluar("[document.getElementById('filtroEstadoPersonal').value,document.getElementById('filtroAsignacionPersonal').value]"), ['todos', 'todos']);
    };
    await limpiar();
    const filtrar = async (estado, asignacion) => {
        const marca = 'filtrar-' + Date.now();
        await conexion.evaluar(`window.__filtroPrevio=${JSON.stringify(marca)};document.getElementById('filtroEstadoPersonal').value=${JSON.stringify(estado)};document.getElementById('filtroAsignacionPersonal').value=${JSON.stringify(asignacion)};document.querySelector('#filtrosPersonal button[type=submit]').click()`);
        await esperar(()=>conexion.evaluar(`window.__filtroPrevio!==${JSON.stringify(marca)} && document.readyState==='complete'`),'filtrar estado y asignación');
        const resultado = await conexion.evaluar(`({estado:document.getElementById('filtroEstadoPersonal').value,asignacion:document.getElementById('filtroAsignacionPersonal').value,tarjetas:Array.from(document.querySelectorAll('.personal-tarjeta .card-title')).map(t=>t.textContent.trim()),contador:document.querySelector('#filtroAsignacionPersonal option[value=pendientes]').textContent})`);
        assert.strictEqual(resultado.estado, estado); assert.strictEqual(resultado.asignacion, asignacion);
        return resultado;
    };
    const vacia = await filtrar('inactivos', 'pendientes');
    assert.strictEqual(vacia.tarjetas.length, 0);
    assert.ok(vacia.contador.endsWith('(0)'));
    await limpiar();
    // Altas exclusivamente ficticias en el servidor SQLite aislado. Se usan
    // las validaciones actuales, sin activar invitaciones ni tocar asignaciones.
    await conexion.evaluar(`(async()=>{
        const rut=n=>{const t=String(n);let s=0;for(let i=0;i<t.length;i++)s+=Number(t[t.length-1-i])*(2+i%6);const d=11-s%11;return t+'-'+(d===11?'0':d===10?'K':String(d));};
        window.__rutsFiltros=[rut(17000001),rut(17000002)];
        const csrf=()=>document.querySelector('[name=csrfmiddlewaretoken]').value;
        for(let i=0;i<2;i++){
            const r=await fetch('/registros/',{method:'POST',headers:{'X-CSRFToken':csrf()},body:new URLSearchParams({rut:window.__rutsFiltros[i],nombre:'Filtro '+(i?'Inactivo':'Activo'),apellido:'Ficticio',password:'Solo-Pruebas-Filtros-2026!',cargo:'Temporero/a',cuartel_id:''})});
            if(!r.ok||!r.redirected)throw Error('No se creó la fixture pendiente');
        }
        const r=await fetch('/trabajadores/'+window.__rutsFiltros[1]+'/estado/',{method:'POST',headers:{'X-CSRFToken':csrf()},body:new URLSearchParams({activo:'0'})});
        if(!r.ok||!r.redirected)throw Error('No se preparó el inactivo ficticio');
    })()`);
    for (const [estadoFiltro, nombres] of [['todos', ['Filtro Activo Ficticio', 'Filtro Inactivo Ficticio']], ['activos', ['Filtro Activo Ficticio']], ['inactivos', ['Filtro Inactivo Ficticio']]]) {
        const pendiente = await filtrar(estadoFiltro, 'pendientes');
        assert.deepStrictEqual(pendiente.tarjetas.sort(), nombres.sort());
        assert.ok(pendiente.contador.endsWith('('+nombres.length+')'));
        const todas = await filtrar(estadoFiltro, 'todos');
        assert.ok(todas.tarjetas.length > nombres.length);
        assert.ok(todas.contador.endsWith('('+nombres.length+')'));
    }
    await conexion.enviar('Emulation.setScriptExecutionDisabled', {value: true});
    await conexion.enviar('Page.navigate', {url: origen + '/recursos-humanos/'});
    await esperar(()=>conexion.evaluar("document.readyState==='complete' && !!document.getElementById('filtrosPersonal')"),'personal sin JavaScript');
    assert.deepStrictEqual((await filtrar('inactivos', 'pendientes')).tarjetas, ['Filtro Inactivo Ficticio']);
    await limpiar();
    await conexion.enviar('Emulation.setScriptExecutionDisabled', {value: false});
    console.log('OK filtros RRHH: envío GET real, cero pendientes sin recuperar todos, pendientes activos/inactivos, Todas, contador, selección y limpiar. Funciona sin JavaScript. Solo SQLite aislada.');
}

async function probarAsignacionRRHH() {
    assert.strictEqual(origen, origenFicticio, 'Asignación solo con SQLite en memoria');
    await entrar('15151515-0');
    await ir('/recursos-humanos/?asignacion=pendientes');
    const ruta = await conexion.evaluar("document.querySelector('a[href$=\"/asignar/\"]').getAttribute('href')");
    assert.ok(await conexion.evaluar("document.body.textContent.includes('Camila Ensayo ficticio')"));
    await ir(ruta);
    assert.ok(await conexion.evaluar("document.getElementById('formAsignarPendiente') && !document.body.textContent.includes('17171717-5')"));
    const capturas = [];
    for (const tema of ['light', 'dark']) {
        if (await conexion.evaluar('document.documentElement.dataset.bsTheme') !== tema) await conexion.evaluar('document.querySelector("[data-tema-toggle]").click()');
        for (const ancho of [320, 768, 1440]) {
            await tamano(ancho); await sinDesbordamiento('asignación RRHH ' + tema + ' ' + ancho);
            if (ancho !== 768) {
                const nombre = 'rrhh-asignacion-' + tema + '-' + ancho;
                await captura(nombre); capturas.push(nombre);
            }
        }
    }
    await tamano(390);
    await conexion.evaluar("document.getElementById('id_cuadrilla').selectedIndex=1");
    assert.strictEqual(await conexion.evaluar("document.getElementById('formAsignarPendiente').checkValidity()"), false, 'Confirmación obligatoria');
    await conexion.evaluar("document.getElementById('id_confirmar').checked=true");
    // Despachar los eventos permite observar el estado antes de navegar. El
    // segundo envío debe cancelarse; después enviar el mismo formulario a Django.
    const envios = await conexion.evaluar(`(() => {
        const f=document.getElementById('formAsignarPendiente');
        if(!f.checkValidity())throw Error('Formulario no válido');
        return [f.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})),
                f.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}))];
    })()`);
    assert.ok(await conexion.evaluar("document.getElementById('confirmarAsignacion').disabled && !document.getElementById('cargaAsignacion').hidden && document.getElementById('textoAsignacion').textContent==='Asignando…'"));
    assert.deepStrictEqual(envios, [true, false], 'El segundo envío se cancela');
    await conexion.evaluar("setTimeout(()=>HTMLFormElement.prototype.submit.call(document.getElementById('formAsignarPendiente')),0);true");
    await esperar(() => conexion.evaluar("location.pathname==='/recursos-humanos/' && document.readyState==='complete' && document.body.textContent.includes('Asignación confirmada')"), 'confirmación real de Django y regreso a pendientes');
    assert.ok(await conexion.evaluar("!document.querySelector('a[href$=\"/asignar/\"]') && !document.body.textContent.includes('Camila Ensayo ficticio')"));
    await ir('/recursos-humanos/');
    assert.ok(await conexion.evaluar("document.body.textContent.includes('Camila Ensayo ficticio')"));
    assert.strictEqual(await conexion.evaluar(`(async()=>{
        const token=document.querySelector('[name=csrfmiddlewaretoken]').value;
        const r=await fetch(${JSON.stringify(ruta)}, {method:'POST',headers:{'X-CSRFToken':token},body:new URLSearchParams({cuadrilla:crypto.randomUUID(),confirmar:'on'})});
        return r.status;
    })()`), 409, 'Un trabajador asignado no se traslada mediante reenvíos');
    console.log('OK asignación RRHH: formulario real, confirmación, spinner, doble clic, POST/CSRF, desaparición de pendientes y rechazo de reenvío. 320/768/1440 y ambos temas. SQLite aislada.');
    console.log('Capturas ficticias: ' + carpeta + ' (' + capturas.join(', ') + ')');
}

async function probarCarcasaOffline() {
    const actualizado = process.argv.includes('--worker-carcasa-anterior');
    const listo = () => esperar(() => conexion.evaluar(
        'document.getElementById("preparacionVisible")?.dataset.estado === "lista"'), 'modo offline preparado', 90000);
    const pendientes = () => conexion.evaluar(`new Promise((ok,no)=>{const q=indexedDB.open('agrokodit-jornada-v1');
        q.onerror=()=>no(q.error);q.onsuccess=()=>{const db=q.result,r=db.transaction('pendientes').objectStore('pendientes').getAll();
        r.onsuccess=()=>{db.close();ok(r.result.map(p=>({uuid:p.uuid,fecha:p.fecha,cantidad:p.cantidad})));};};})`);
    const red = async offline => {
        fallosOffline.sinRed = offline;
        await conexion.enviar('Network.emulateNetworkConditions', {offline,latency:0,downloadThroughput:-1,uploadThroughput:-1});
        await esperar(() => conexion.evaluar(`navigator.onLine === ${!offline}`), 'red de página y proxy aislados');
    };
    await entrar('11111111-1', false); await listo();
    const preparado = await conexion.evaluar(`(async()=>{
        const r=await navigator.serviceWorker.ready, nombres=await caches.keys();
        const publica=new URL('/pwa/entregas/',location.origin).href;
        return {control:!!navigator.serviceWorker.controller,
            recursos:await new Promise(ok=>{const c=new MessageChannel();c.port1.onmessage=e=>ok(e.data);navigator.serviceWorker.controller.postMessage({type:'VERIFICAR_PUBLICA'},[c.port2]);}),
            caches:nombres.filter(n=>/^agrokodit-publica-v\\d+$/.test(n)),
            carcasa:!!(await caches.match(publica)),ruta:new URL(r.scope).pathname};})()`);
    assert.ok(preparado.control && preparado.recursos.ok && preparado.recursos.verificado && preparado.carcasa);
    assert.strictEqual(preparado.ruta, '/');
    console.log('Preparación comprobada antes del corte: '+JSON.stringify(preparado));
    let anteriores = [];
    if (actualizado) {
        await red(true);
        await buscarYSeleccionarTrabajador('22222222-2');
        await conexion.evaluar('document.getElementById("formRegistroCosecha").requestSubmit()');
        await esperar(async()=>(await pendientes()).length===1, 'pendiente ficticio anterior');
        anteriores = await pendientes();
        fallosOffline.modo='error';
        await red(false);
        await conexion.evaluar("localStorage.setItem('ensayo-carcasa-conservar','si')");
        fallosOffline.workerCarcasaAnterior=false;
        await conexion.evaluar('(async()=>{const r=await navigator.serviceWorker.getRegistration();await r.update();})()');
        await esperar(()=>conexion.evaluar('!!document.querySelector("#actualizacionAgroKODIT button")'),'actualización disponible');
        await conexion.evaluar('window.__antesRelevo=true;document.querySelector("#actualizacionAgroKODIT button").click()');
        await esperar(()=>conexion.evaluar('window.__antesRelevo===undefined && !!document.getElementById("jornadaOffline")'),'relevo del worker');
        await listo();
        assert.deepStrictEqual(await pendientes(), anteriores);
        assert.strictEqual(await conexion.evaluar("localStorage.getItem('ensayo-carcasa-conservar')"),'si');
    }
    await conexion.enviar('Page.bringToFront');
    await red(true);
    // Misma navegación automática de sesión que la captura del usuario, no goto artificial.
    await conexion.evaluar('document.dispatchEvent(new Event("visibilitychange"))');
    await esperar(()=>conexion.evaluar('document.readyState === "complete" && (document.getElementById("jornadaOffline")?.dataset.publica === "si" || !!document.querySelector(".error-code"))'),
        'carcasa pública o error reproducido');
    const estado = await conexion.evaluar(`({publica:document.getElementById('jornadaOffline')?.dataset.publica==='si',
        ruta:location.pathname,error:document.querySelector('.error-code')?.textContent.trim()||null})`);
    await captura(estado.publica ? 'carcasa-offline-corregida' : 'carcasa-offline-fallo');
    assert.ok(estado.publica, 'Navegación offline falló pese a Listo y caché completa: '+JSON.stringify(estado));
    assert.strictEqual(estado.ruta, '/pwa/entregas/');
    await listo();
    assert.deepStrictEqual(await pendientes(), anteriores);
    assert.ok(await conexion.evaluar("caches.has('agrokodit-publica-v36')"), 'Recursos preparados por la versión corregida');
    await conexion.enviar('Page.reload'); await listo();
    assert.deepStrictEqual(await pendientes(), anteriores);
    assert.ok(await conexion.evaluar(`(async()=>{for(const n of await caches.keys()){
        const c=await caches.open(n);if((await c.keys()).some(q=>['/planillera/','/sesion/estado/'].includes(new URL(q.url).pathname)))return false;}return true;})()`));
    console.log('OK carcasa offline: '+(actualizado?'actualización v34, pendiente y almacenamiento conservados':'instalación nueva')+
        '; navegación automática, URL pública explícita y recarga. Mismo WSGI/DEBUG=False del ensayo; SQLite ficticio, sin Atlas.');
    console.log('Evidencia aislada: '+carpeta);
}

async function probarArranqueOffline() {
    assert.ok(origen.startsWith('http://127.0.0.1:'), 'Solo proxy local y SQLite');
    const anterior = process.argv.includes('--solo-arranque-actualizacion');
    const listo = () => esperar(() => conexion.evaluar("document.getElementById('preparacionVisible')?.dataset.estado==='lista' && document.getElementById('preparacionVisible').textContent==='Listo para trabajar sin conexión'"), 'recursos y catálogo verificados', 90000);
    const comprobarTema = async () => {
        const estilos = await conexion.evaluar(`(async()=>{
            const enlace=document.querySelector('link[href*="/css/tema.css"]');
            const nombres=(await caches.keys()).filter(n=>/^agrokodit-publica-v\\d+$/.test(n)).sort((a,b)=>Number(a.split('-v').pop())-Number(b.split('-v').pop()));
            const copia=await (await caches.open(nombres.at(-1))).match(enlace.href);
            const respuesta=await fetch(enlace.href);
            return {version:new URL(enlace.href).search,cacheada:!!copia,
                css:respuesta.ok && (respuesta.headers.get('Content-Type')||'').includes('text/css'),
                aplicada:!!enlace.sheet && enlace.sheet.cssRules.length>0,
                color:getComputedStyle(document.documentElement).getPropertyValue('--app-acento').trim()};
        })()`);
        assert.strictEqual(estilos.version, '?v=tema-neutro-2', 'La página solicita el CSS actual');
        assert.ok(estilos.cacheada && estilos.css && estilos.aplicada && estilos.color, 'URL exacta del tema preparada y aplicada, también sin red: '+JSON.stringify(estilos));
    };
    const pendientes = () => conexion.evaluar("new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,q=db.transaction('pendientes').objectStore('pendientes').getAll();q.onsuccess=()=>{db.close();resolve(q.result.map(p=>({uuid:p.uuid,fecha:p.fecha,cantidad:p.cantidad})));};};})");
    const red = async offline => {
        fallosOffline.sinRed = offline;
        await conexion.enviar('Network.emulateNetworkConditions', {offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1});
    };
    async function cerrarYAbrirDesdeIcono() {
        // Cerrar Edge por completo, manteniendo el perfil persistente y sus almacenes.
        const argumentos = navegador.spawnargs.slice(1), proceso = navegador;
        await conexion.enviar('Browser.close'); conexion.ws.close();
        await esperar(() => proceso.exitCode !== null, 'cierre completo de navegador');
        // Windows puede tardar en liberar el bloqueo del perfil tras actualizar
        // el worker. Reabrir el mismo perfil; nunca borrarlo como recuperación.
        await pausa(1500);
        let erroresArranque = '', puertoNuevo = null;
        const iniciar = () => {
            puertoNuevo = null;
            const nuevo = spawn(proceso.spawnargs[0], argumentos, {windowsHide: true, stdio: ['ignore', 'ignore', 'pipe']});
            let salida = '';
            nuevo.stderr.on('data', dato => {
                salida += dato; erroresArranque += dato;
                const direccion = salida.match(/DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)\//);
                if (direccion) puertoNuevo = direccion[1];
            });
            return nuevo;
        };
        navegador = iniciar();
        let intentos = 1;
        const puerto = await esperar(async () => {
            if (navegador.exitCode !== null && intentos < 4) {
                await pausa(500); intentos++;
                navegador = iniciar();
            }
            // En Windows leer repetidamente DevToolsActivePort impide a Edge
            // reescribirlo (0x20). Usar el puerto emitido por el proceso nuevo.
            const valor = puertoNuevo;
            if (!valor) return false;
            try { const r = await fetch('http://127.0.0.1:' + valor + '/json/list', {signal: AbortSignal.timeout(1500)}); return r.ok && valor; } catch { return false; }
        }, 'nuevo proceso de Edge con el mismo perfil', 30000).catch(error => {
            fs.writeFileSync(path.join(carpeta, 'reinicio-edge.log'), erroresArranque);
            throw new Error(error.message + '; intentos=' + intentos + '; salida=' + navegador.exitCode + '; señal=' + navegador.signalCode + '. Diagnóstico local: reinicio-edge.log');
        });
        depuracion = puerto;
        const pestañas = await (await fetch('http://127.0.0.1:' + puerto + '/json/list')).json();
        conexion = new CDP(pestañas.find(p => p.type === 'page').webSocketDebuggerUrl);
        await conexion.enviar('Page.enable'); await conexion.enviar('Network.enable'); await red(true);
        // La URL coincide con start_url del manifest, no una pantalla visitada a mano.
        await ir('/'); await listo();
    }
    let original;
    if (anterior) {
        await entrar('11111111-1', false);
        if (process.argv.includes('--worker-css-anterior')) await listo();
        else await esperar(() => conexion.evaluar("!document.getElementById('reintentarModoOffline').hidden"), 'worker antiguo no acredita preparación nueva', 90000);
        // Datos ficticios equivalentes al formato existente: catálogo firmado por
        // Django y una entrega pendiente, sin inventar permisos ni consumirla.
        original = await conexion.evaluar(`(async()=>{
            const s=await(await fetch('/planillera/offline/estado/')).json();
            const d=await(await fetch('/planillera/offline/preparar/',{method:'POST',headers:{'X-CSRFToken':s.csrf}})).json();
            if(!d.firma||d.propietario!==s.propietario)throw Error('No se obtuvo catálogo autorizado');
            const t=d.jornada.trabajadores.find(t=>t.modalidad==='INDIVIDUAL');
            localStorage.setItem('prueba-actualizacion-css','conservar');
            const p={uuid:crypto.randomUUID(),propietario:s.propietario,firma:d.firma,qr:t.qr,cantidad:1,fecha:new Date().toISOString(),estado:'pendiente'};
            await new Promise((ok,no)=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result;const tx=db.transaction(['jornadas','meta','pendientes'],'readwrite');tx.objectStore('jornadas').put(d);tx.objectStore('meta').put(s.propietario,'activa');tx.objectStore('pendientes').put(p);tx.oncomplete=()=>{db.close();ok();};tx.onerror=()=>no(tx.error);};});
            return {uuid:p.uuid,fecha:p.fecha,cantidad:p.cantidad};
        })()`);
        fallosOffline.modo = 'error';
        fallosOffline.workerAnterior = false;
        await ir('/planillera/');
        if (process.argv.includes('--worker-css-anterior')) {
            // v32 ya cumple el protocolo: aplicar mediante el consentimiento existente.
            await conexion.evaluar('(async()=>{window.__antesActualizarTema=true;const r=await navigator.serviceWorker.getRegistration();await r.update();})()');
            await esperar(() => conexion.evaluar('!!document.querySelector("#actualizacionAgroKODIT button")'), 'actualización v32 disponible');
            await conexion.evaluar('document.querySelector("#actualizacionAgroKODIT button").click()');
            await esperar(() => conexion.evaluar('window.__antesActualizarTema === undefined && document.readyState === "complete" && !!document.getElementById("jornadaOffline")'), 'recarga tras aceptar el worker nuevo');
        }
        await listo();
        assert.deepStrictEqual(await pendientes(), [original], 'Actualización conserva UUID y captura anterior');
        assert.strictEqual(await conexion.evaluar("localStorage.getItem('prueba-actualizacion-css')"), 'conservar', 'Actualización conserva el almacenamiento local existente');
    } else {
        // Instalación nueva y login sin seleccionar «Mantener mi sesión».
        fallosOffline.cortarPreparacion = true;
        await entrar('11111111-1', false);
        await esperar(() => fallosOffline.sinRed, 'corte de red durante preparación');
        await red(true);
        await esperar(() => conexion.evaluar("!document.getElementById('reintentarModoOffline').hidden"), 'preparación incompleta visible', 90000);
        assert.notStrictEqual(await conexion.evaluar("document.getElementById('preparacionVisible').dataset.estado"), 'lista');
        await red(false); await listo();
        // Un error de datos también debe permitir reintentar sin borrar el catálogo.
        fallosOffline.errorPreparacion = true;
        await conexion.evaluar("document.getElementById('prepararJornada').click()");
        await esperar(() => conexion.evaluar("!document.getElementById('reintentarModoOffline').hidden"), 'error de preparación con reintento');
        fallosOffline.errorPreparacion = false;
        await conexion.evaluar("document.getElementById('reintentarModoOffline').click()"); await listo();
    }
    await comprobarTema();
    // Una respuesta 502 genérica no es el error «tunnel» real, pero comprueba el fallback HTTP.
    fallosOffline.errorArranque = true;
    await conexion.enviar('Page.navigate', {url: origen + '/'});
    await esperar(() => conexion.evaluar("['/','/planillera/'].includes(location.pathname) && document.readyState==='complete' && !!document.getElementById('jornadaOffline')"), 'fallback o panel revalidado tras 502');
    await listo();
    assert.ok(await conexion.evaluar("document.getElementById('jornadaOffline').dataset.publica==='si' || (location.pathname==='/planillera/' && !document.documentElement.classList.contains('sesion-verificando'))"), 'Carcasa pública o panel autorizado por el servidor');
    fallosOffline.errorArranque = false;
    if (!anterior) {
        await red(true);
        await buscarYSeleccionarTrabajador('22222222-2');
        await conexion.evaluar("document.getElementById('formRegistroCosecha').requestSubmit()");
        await esperar(async () => (await pendientes()).length === 1, 'entrega individual offline');
        [original] = await pendientes();
    } else await red(true);
    await cerrarYAbrirDesdeIcono();
    await comprobarTema();
    assert.deepStrictEqual(await pendientes(), [original], 'Cierre completo conserva la captura');
    await conexion.enviar('Page.reload', {});
    await listo();
    assert.deepStrictEqual(await pendientes(), [original], 'Recarga offline conserva el UUID');
    assert.strictEqual(await conexion.evaluar("document.getElementById('jornadaOffline').dataset.publica"), 'si');
    await comprobarTema();
    // La sesión normal puede caducar al cerrar el navegador: autenticar de nuevo
    // en el servidor aislado y sincronizar con las mismas validaciones y UUID.
    await red(false); fallosOffline.modo = 'error';
    await entrar('11111111-1', false); await listo();
    fallosOffline.modo = null;
    await conexion.evaluar("document.getElementById('sincronizarEntregas').click()");
    await esperar(async () => (await pendientes()).length === 0, 'acuse retira únicamente el pendiente confirmado', 60000);
    assert.ok((fallosOffline.cargas || []).filter(p => p.uuid === original.uuid).length >= 1);
    console.log('OK arranque ' + (anterior ? 'desde worker '+(process.argv.includes('--worker-css-anterior')?'v32':'v21')+' y almacenamiento existente' : 'desde instalación nueva, sin casilla de recordar') + ': preparación automática, ' + (anterior ? 'actualización con pendiente previo' : 'interrupción/reintento') + ', HTTP 502 simulado, cierre completo de Edge, start_url, recarga offline, UUID conservado y sincronización. Android/tunnel real pendientes.');
}

async function probarPerfilesResponsivos() {
    assert.strictEqual(origen, origenFicticio, 'Solo SQLite aislado');
    const resultados = [], referencias = {};
    async function comprobar(nombre, ancho) {
        const datos = await conexion.evaluar(`(() => {
            const visible=e=>!!e&&e.getBoundingClientRect().width>0&&getComputedStyle(e).display!=='none';
            const tarjetas=[...document.querySelectorAll('#contenidoAplicacion .card')].filter(visible);
            return {ancho:innerWidth,documento:document.documentElement.scrollWidth,
                tarjetasDentro:tarjetas.every(e=>{const r=e.getBoundingClientRect();return r.left>=-1&&r.right<=innerWidth+1}),
                movil:visible(document.querySelector('.navegacion-movil')),
                escritorio:visible(document.querySelector('nav.navbar.d-none.d-lg-flex')),
                inferior:visible(document.querySelector('.navegacion-inferior'))};
        })()`);
        assert.ok(datos.documento <= ancho + 1 && datos.tarjetasDentro, nombre + ': contenido fuera de la pantalla ' + JSON.stringify(datos));
        assert.strictEqual(datos.movil, ancho < 992, nombre + ': navbar móvil');
        if (!nombre.startsWith('administrador')) assert.strictEqual(datos.escritorio, ancho >= 992, nombre + ': navbar escritorio');
        if (nombre.startsWith('temporero') || nombre.startsWith('planillera')) assert.strictEqual(datos.inferior, ancho < 992, nombre + ': barra inferior');
        resultados.push({pantalla: nombre, ancho, correcta: true});
    }
    const tema = valor => conexion.evaluar('document.documentElement.dataset.bsTheme=' + JSON.stringify(valor));
    const foto = async nombre => { await conexion.enviar('Page.bringToFront'); await captura(nombre); };
    for (const [rol, cuenta, ruta] of [
        ['temporero', '22222222-2', '/'], ['planillera', '11111111-1', '/planillera/'],
        ['jefe', '12121212-9', '/jefe-cuadrilla/'], ['administrador', '88888888-8', '/'],
        ['rrhh', '15151515-0', '/recursos-humanos/']
    ]) {
        await entrar(cuenta);
        for (const ancho of [320, 390, 768, 1024, 1440]) for (const color of ['light', 'dark']) {
            if (['administrador', 'rrhh'].includes(rol) && ![390, 1440].includes(ancho)) continue;
            await ir(ruta); await tamano(ancho); await tema(color); await pausa(100);
            if (rol === 'planillera') {
                await buscarYSeleccionarTrabajador('22222222-2');
                assert.ok(await conexion.evaluar("document.getElementById('id_cantidad').readOnly && document.getElementById('id_cantidad').value==='1' && document.querySelectorAll('#formRegistroCosecha').length===1 && !!document.querySelector('#formRegistroCosecha [name=csrfmiddlewaretoken]')"));
                const distribucion = await conexion.evaluar("getComputedStyle(document.querySelector('.planillera-distribucion')).gridTemplateColumns.split(' ').length");
                assert.strictEqual(distribucion, ancho >= 992 ? 2 : 1);
            }
            await comprobar(rol + '-principal-' + color, ancho);
            await foto(rol + '-' + ancho + '-' + color);
            if (rol === 'temporero') {
                if (ancho >= 992) assert.strictEqual(await conexion.evaluar("getComputedStyle(document.querySelector('.temporero-indicadores')).gridTemplateColumns.split(' ').length"), 4);
                await conexion.evaluar("document.querySelector('[data-panel-enlace=qr]').click()");
                await esperar(() => conexion.evaluar("!!document.querySelector('#miCodigoQR svg')"), 'QR propio legible');
                assert.ok(await conexion.evaluar("document.querySelector('#miCodigoQR').getBoundingClientRect().width>=200"));
                await comprobar('temporero-qr-' + color, ancho); await foto('temporero-qr-' + ancho + '-' + color);
                await ir('/historial/'); await tema(color);
                await comprobar('temporero-historial-' + color, ancho);
                const columnas = await conexion.evaluar("getComputedStyle(document.querySelector('.historial-distribucion')).gridTemplateColumns.split(' ').length");
                assert.strictEqual(columnas, ancho >= 992 ? 2 : 1);
                const otro = await conexion.evaluar("document.querySelector('a.dia-calendario:not(.seleccionado)')?.dataset.fecha");
                if (otro) {
                    await conexion.evaluar("document.querySelector('a.dia-calendario:not(.seleccionado)').click()");
                    await esperar(() => conexion.evaluar("document.getElementById('historialTemporero').dataset.cargando==='no' && document.getElementById('detalleHistorialDia').dataset.fecha===" + JSON.stringify(otro)), 'detalle parcial');
                }
                await foto('temporero-historial-' + ancho + '-' + color);
            } else if (rol === 'planillera') {
                await conexion.evaluar("document.querySelector('[data-seccion=cuadrillas]').click()");
                await esperar(() => conexion.evaluar("document.getElementById('cuadrillas-panel').classList.contains('active')"), 'Bines');
                await comprobar('planillera-bines-' + color, ancho); await foto('planillera-bines-' + ancho + '-' + color);
                await conexion.evaluar("document.querySelector('[data-seccion=entregas]').click();document.querySelector('[data-bs-target=\"#menuPlanillera\"]').click()");
                await esperar(() => conexion.evaluar("document.getElementById('menuPlanillera').classList.contains('show')"), 'opciones de jornada');
                assert.ok(await conexion.evaluar("!!document.getElementById('sincronizarEntregas') && !!document.getElementById('respaldarPendientes') && !!document.getElementById('prepararJornada')"));
                await conexion.evaluar("bootstrap.Offcanvas.getInstance(document.getElementById('menuPlanillera')).hide()");
                await esperar(() => conexion.evaluar("!document.getElementById('menuPlanillera').classList.contains('show')"), 'cerrar opciones');
            } else if (rol === 'jefe') {
                assert.strictEqual(await conexion.evaluar("(()=>{const r=document.createRange();r.selectNodeContents(document.querySelector('.jefe-filtros button'));return r.getClientRects().length;})()"), 1, 'Consultar legible en una línea');
                for (const seccion of ['integrantes', 'registros']) {
                    await conexion.evaluar("document.querySelector('[data-panel-enlace=" + seccion + "]').click()");
                    await comprobar('jefe-' + seccion + '-' + color, ancho); await foto('jefe-' + seccion + '-' + ancho + '-' + color);
                }
            } else {
                assert.ok(await conexion.evaluar("!document.querySelector('link[href*=\"perfiles.css\"]')"), 'No cargar estilos de perfiles en ' + rol);
                referencias[rol + '-' + ancho + '-' + color] = await conexion.evaluar(`(() => {const e=document.querySelector('#contenidoAplicacion>.container');const c=e.getBoundingClientRect();return {x:c.x,y:c.y,width:c.width,height:c.height,padding:getComputedStyle(e).padding,cardPadding:getComputedStyle(e.querySelector('.card-body')).padding,fuente:getComputedStyle(e.querySelector('h1,h2')).fontSize,anchoDocumento:document.documentElement.scrollWidth};})()`);
            }
        }
    }
    fs.writeFileSync(path.join(carpeta, 'referencias.json'), JSON.stringify(referencias, null, 2));
    fs.writeFileSync(path.join(carpeta, 'perfiles-resultados.json'), JSON.stringify(resultados, null, 2));
    console.log('OK perfiles: ' + resultados.length + ' comprobaciones de pantallas; 320/390/768/1024/1440, ambos temas, QR, calendario parcial, búsqueda, Bines y opciones. Solo SQLite en memoria. Capturas: ' + carpeta);
}

async function probarHistorialTemporero() {
    assert.strictEqual(origen, origenFicticio, 'Solo SQLite desechable para estas pruebas');
    await tamano(1440);
    await entrar('22222222-2');
    await ir('/historial/');
    const hoy = await conexion.evaluar('document.getElementById("historialTemporero").dataset.hoy');
    const mes = hoy.slice(0, 7);
    const listo = fecha => esperar(() => conexion.evaluar(`document.getElementById('historialTemporero').dataset.cargando==='no' && document.getElementById('detalleHistorialDia')?.dataset.fecha===${JSON.stringify(fecha)} && document.getElementById('graficoHistorial')?.dataset.fecha===${JSON.stringify(fecha)} && !document.getElementById('contenedorDetalleHistorial').classList.contains('historial-detalle-oculto')`), 'grafico y detalle actualizados ' + fecha);
    const pulsar = fecha => conexion.evaluar(`document.querySelector('[data-fecha="${fecha}"]').click()`);
    const errores = [];
    const solicitudes = [];
    let modo = 'normal', retenida = null;
    conexion.alEvento = evento => {
        if (evento.method !== 'Fetch.requestPaused') return;
        const p = evento.params;
        (async () => {
            solicitudes.push(Object.entries(p.request.headers).find(([nombre]) => nombre.toLowerCase() === 'x-historial-parte')?.[1]);
            if (modo === 'retener') {
                modo = 'normal';
                retenida = {peticion: p, cuerpo: await conexion.enviar('Fetch.getResponseBody', {requestId: p.requestId})};
                return;
            }
            if (modo === 'error') {
                modo = 'normal';
                await conexion.enviar('Fetch.fulfillRequest', {requestId: p.requestId, responseCode: 500,
                    responseHeaders: [{name: 'Content-Type', value: 'application/json'}], body: Buffer.from('{}').toString('base64')});
                return;
            }
            if (modo === 'malformado') {
                modo = 'normal';
                const cuerpo = await conexion.enviar('Fetch.getResponseBody', {requestId:p.requestId});
                const datos = JSON.parse(cuerpo.base64Encoded ? Buffer.from(cuerpo.body,'base64').toString() : cuerpo.body);
                datos.detalle = '<section id="detalleHistorialDia" data-fecha="1900-01-01"></section>';
                await conexion.enviar('Fetch.fulfillRequest', {requestId:p.requestId,responseCode:200,
                    responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify(datos)).toString('base64')});
                return;
            }
            await conexion.enviar('Fetch.continueRequest', {requestId: p.requestId});
        })().catch(error => errores.push(error.message));
    };
    await conexion.enviar('Fetch.enable', {patterns: [{urlPattern: origen + '/historial/*', requestStage: 'Response'}]});
    await conexion.evaluar("window.__documentoHistorial='conservado'; window.__calendarioInicial=document.getElementById('calendarioHistorial')");
    // La navegación mensual y la diaria conservan el documento y los temas.
    const anterior = await conexion.evaluar("new URL(document.querySelector('a.mes-calendario').href).searchParams.get('mes')");
    await conexion.evaluar("document.querySelector('a.mes-calendario[aria-label=\"Mes anterior\"]').click()");
    await listo(anterior + '-01');
    const altoAnterior = await conexion.evaluar("document.getElementById('calendarioHistorial').getBoundingClientRect().height");
    await conexion.evaluar("document.querySelector('a.mes-calendario[aria-label=\"Mes siguiente\"]').click()");
    await listo(hoy);
    const altoActual = await conexion.evaluar("document.getElementById('calendarioHistorial').getBoundingClientRect().height");
    assert.ok(Math.abs(altoAnterior - altoActual) < 1, 'Altura estable entre meses en escritorio: '+JSON.stringify({altoAnterior,altoActual}));
    if (Number(hoy.slice(-2)) < 3) {
        await conexion.evaluar("document.querySelector('a.mes-calendario[aria-label=\"Mes anterior\"]').click()");
        await listo(anterior + '-01');
    }
    const fechas = await conexion.evaluar("Array.from(document.querySelectorAll('a.dia-calendario')).map(a=>a.dataset.fecha)");
    const [primera, segunda] = fechas;
    const tercera = fechas.at(-1);
    await conexion.evaluar("window.__calendarioDia=document.getElementById('calendarioHistorial')");
    // Respuesta antigua que llega tarde, incluso si el transporte ignora abort().
    await conexion.evaluar("window.__AbortOriginal=window.AbortController; window.AbortController=class extends window.__AbortOriginal {abort(){}};");
    modo = 'retener';
    await pulsar(primera);
    await esperar(() => retenida, 'retener la primera respuesta real');
    assert.ok(await conexion.evaluar("document.getElementById('contenedorDetalleHistorial').getAttribute('aria-hidden')==='true' && !document.getElementById('cargaHistorial').hidden && !!document.querySelector('.solicitado')"), 'No mostrar el detalle anterior durante la carga');
    await pulsar(segunda);
    await listo(segunda);
    const pendiente = retenida;
    await conexion.enviar('Fetch.fulfillRequest', {requestId: pendiente.peticion.requestId, responseCode: pendiente.peticion.responseStatusCode,
        responseHeaders: pendiente.peticion.responseHeaders.filter(h => !['content-length', 'content-encoding'].includes(h.name.toLowerCase())),
        body: pendiente.cuerpo.base64Encoded ? pendiente.cuerpo.body : Buffer.from(pendiente.cuerpo.body).toString('base64')});
    await pausa(150);
    assert.strictEqual(await conexion.evaluar("document.getElementById('detalleHistorialDia').dataset.fecha"), segunda, 'Descartar la respuesta fuera de orden');
    assert.ok(await conexion.evaluar("window.__calendarioDia===document.getElementById('calendarioHistorial') && window.__documentoHistorial==='conservado'"), 'Cambiar de día no reconstruye el calendario ni el documento');
    await conexion.evaluar('window.AbortController=window.__AbortOriginal');
    // Clics consecutivos con la cancelación real y sin peticiones duplicadas por un mismo destino.
    await conexion.evaluar(`document.querySelector('[data-fecha="${primera}"]').click(); document.querySelector('[data-fecha="${tercera}"]').click();`);
    await listo(tercera);
    // Error real HTTP y recuperación, conservando la URL solicitada.
    modo = 'error';
    await pulsar(primera);
    await esperar(() => conexion.evaluar("!document.getElementById('reintentarHistorial').hidden"), 'reintento visible');
    assert.ok(await conexion.evaluar("document.getElementById('contenedorDetalleHistorial').classList.contains('historial-detalle-oculto')"));
    await conexion.evaluar("document.getElementById('reintentarHistorial').click()");
    await listo(primera);
    // Atrás/Adelante vuelve a consultar el dinero, sin utilizar un resultado guardado.
    await pulsar(segunda); await listo(segunda);
    await conexion.evaluar('history.back()'); await listo(primera);
    await conexion.evaluar('history.forward()'); await listo(segunda);
    // Teclado: Enter selecciona el día sin cambiar la posición del calendario.
    await conexion.evaluar(`document.querySelector('[data-fecha="${tercera}"]').focus({preventScroll:true})`);
    await conexion.enviar('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13});
    await conexion.enviar('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13});
    await listo(tercera);
    // Una respuesta retenida no roba el foco que el usuario movio fuera del grafico.
    const liberar = async () => {
        const p = retenida; retenida = null;
        await conexion.enviar('Fetch.fulfillRequest', {requestId:p.peticion.requestId,responseCode:p.peticion.responseStatusCode,
            responseHeaders:p.peticion.responseHeaders.filter(h=>!['content-length','content-encoding'].includes(h.name.toLowerCase())),
            body:p.cuerpo.base64Encoded?p.cuerpo.body:Buffer.from(p.cuerpo.body).toString('base64')});
    };
    modo='retener'; retenida=null;
    const barraFecha=await conexion.evaluar("document.querySelectorAll('[data-grafico-fecha]')[4].dataset.graficoFecha");
    await conexion.evaluar(`document.querySelector('[data-grafico-fecha="${barraFecha}"]').focus();document.querySelector('[data-grafico-fecha="${barraFecha}"]').click()`);
    await esperar(()=>retenida,'respuesta pendiente para comprobar foco');
    await conexion.evaluar("window.__focoFuera=document.querySelector('.leyenda-calendario a');window.__focoFuera.focus()");
    await liberar(); await listo(barraFecha);
    assert.ok(await conexion.evaluar('document.activeElement===window.__focoFuera'),'No robar foco al responder');
    await conexion.evaluar("document.querySelector('.leyenda-calendario a').click()"); await listo(hoy);
    modo='retener'; retenida=null;
    await pulsar(segunda); await esperar(()=>retenida,'enfocar barra durante consulta del calendario');
    const fechaFoco=await conexion.evaluar("(()=>{const b=document.querySelectorAll('[data-grafico-fecha]')[2];b.focus();return b.dataset.graficoFecha})()");
    await liberar(); await listo(segunda);
    assert.strictEqual(await conexion.evaluar('document.activeElement.dataset.graficoFecha'),fechaFoco,'Conservar foco vigente en barra reemplazada');
    const antesHover=solicitudes.length;
    await conexion.evaluar("document.getElementById('contenedorGraficoHistorial').dispatchEvent(new PointerEvent('pointerleave'))");
    assert.strictEqual(await conexion.evaluar("document.getElementById('vistaFechaHistorial').textContent"),await conexion.evaluar('document.activeElement.dataset.vistaFecha'),'Pointerleave conserva preview del foco');
    assert.strictEqual(solicitudes.length,antesHover,'Foco y preview no hacen GET');
    modo='retener'; retenida=null;
    await conexion.evaluar("document.querySelector('a.mes-calendario[aria-label=\"Mes anterior\"]').click()");
    await esperar(()=>retenida,'foco en una ventana que va a desaparecer');
    await conexion.evaluar("document.querySelector('[data-grafico-fecha]').focus()");
    await liberar(); await listo(anterior+'-01');
    assert.strictEqual(await conexion.evaluar('document.activeElement.dataset.graficoFecha'),anterior+'-01','Fallback a seleccionada si la barra enfocada ya no existe');
    await conexion.evaluar("document.querySelector('.leyenda-calendario a').click()"); await listo(hoy);
    // Una respuesta incoherente no modifica ninguno de los fragmentos.
    await conexion.evaluar("window.__graficoPrevio=document.getElementById('graficoHistorial')");
    modo='malformado'; await pulsar(primera);
    await esperar(()=>conexion.evaluar("!document.getElementById('reintentarHistorial').hidden"),'respuesta incoherente rechazada');
    assert.ok(await conexion.evaluar("window.__graficoPrevio===document.getElementById('graficoHistorial')"),'No commit parcial de datos malformados');
    await conexion.evaluar("document.getElementById('reintentarHistorial').click()"); await listo(primera);
    await conexion.evaluar("document.querySelector('.leyenda-calendario a').click()"); await listo(hoy);
    // Siete columnas completas por toque, incluso cero, desconocidos y sin entregas.
    await tamano(390);
    const siete=await conexion.evaluar("Array.from(document.querySelectorAll('[data-grafico-fecha]')).map(b=>b.dataset.graficoFecha)");
    assert.strictEqual(siete.length,7);
    assert.ok(await conexion.evaluar("document.querySelector('[data-grafico-fecha=\"2026-11-30\"]').dataset.vistaImporte==='$0' && document.querySelector('[data-grafico-fecha=\"2026-11-29\"]').dataset.vistaImporte==='Por confirmar' && document.querySelector('[data-grafico-fecha=\"2026-12-01\"]').dataset.vistaImporte==='Sin entregas registradas'"));
    for (const fecha of siete) {
        await conexion.evaluar(`document.querySelector('[data-grafico-fecha="${fecha}"]').scrollIntoView({block:'center'})`);
        const punto=await esperar(()=>conexion.evaluar(`(()=>{const b=document.querySelector('[data-grafico-fecha="${fecha}"]');const r=b.getBoundingClientRect();const x=r.x+r.width/2,y=r.y+8;return document.elementFromPoint(x,y)?.closest('a')===b?{x,y}:false})()`),'columna visible y libre para toque');
        await conexion.enviar('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[punto]});
        await conexion.enviar('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]}); await listo(fecha);
        assert.strictEqual(await conexion.evaluar("document.activeElement.dataset.graficoFecha"),fecha,'Foco tras toque');
        await conexion.evaluar("document.querySelector('.leyenda-calendario a').click()"); await listo(hoy);
    }
    // Cada barra es alcanzable por teclado; flecha solo mueve foco, Enter selecciona.
    await tamano(1440);
    const antesTeclado=solicitudes.length;
    await conexion.evaluar("document.querySelector('[data-grafico-fecha]').focus()");
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'ArrowRight',code:'ArrowRight',windowsVirtualKeyCode:39});
    assert.strictEqual(solicitudes.length,antesTeclado);
    const tecladoFecha=await conexion.evaluar('document.activeElement.dataset.graficoFecha');
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13}); await listo(tecladoFecha);
    // Ventana de enero mantiene fechas de diciembre; barra cruza el calendario y la URL.
    await conexion.evaluar(`document.querySelector('.leyenda-calendario a').href='/historial/?mes=2026-01&fecha=2026-01-03';document.querySelector('.leyenda-calendario a').click()`); await listo('2026-01-03');
    await conexion.evaluar("document.querySelector('[data-grafico-fecha=\"2025-12-28\"]').click()"); await listo('2025-12-28');
    assert.strictEqual(await conexion.evaluar("new URL(location.href).searchParams.get('mes')"),'2025-12');
    await conexion.evaluar(`document.querySelector('.leyenda-calendario a').href='/historial/';document.querySelector('.leyenda-calendario a').click()`); await listo(hoy);
    await conexion.evaluar("document.querySelector('[data-grafico-fecha]').focus()");
    for (let n=0;n<7;n++) {
        assert.strictEqual(await conexion.evaluar('document.activeElement.dataset.graficoFecha'),siete[n],'Siete barras alcanzables en el orden de Tab');
        if(n<6) {
            await conexion.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
            await conexion.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
        }
    }
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    assert.ok(await conexion.evaluar("Array.from(document.querySelectorAll('#historialTemporero .dia-calendario,#historialTemporero .historial-importe')).every(e=>getComputedStyle(e).transitionDuration==='0s')"),'Movimiento reducido sin transiciones');
    await conexion.enviar('Emulation.setEmulatedMedia',{features:[]});
    for (const ancho of [320, 390, 768, 1440]) for (const tema of ['light', 'dark']) {
        await tamano(ancho);
        await conexion.evaluar('document.documentElement.dataset.bsTheme=' + JSON.stringify(tema));
        assert.ok(await conexion.evaluar(`Array.from(document.querySelectorAll('.tabla-calendario .semana-vacia')).every(f=>getComputedStyle(f).display===${JSON.stringify(ancho<768?'none':'table-row')})`),'Solo filas vacias ocultas en movil');
        const contraste=await conexion.evaluar(`(()=>{const r=document.getElementById('historialTemporero'),s=getComputedStyle(r);const lum=c=>{const a=c.match(/[\\d.]+/g).slice(0,3).map(Number).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4});return a[0]*.2126+a[1]*.7152+a[2]*.0722};const a=lum(s.color),b=lum(s.backgroundColor);return(Math.max(a,b)+.05)/(Math.min(a,b)+.05)})()`);
        assert.ok(contraste>=4.5,'Contraste del texto principal '+ancho+tema);
        const rectangulo = await conexion.evaluar("({alto:document.getElementById('calendarioHistorial').getBoundingClientRect().height,top:document.getElementById('calendarioHistorial').getBoundingClientRect().top,scroll:scrollY})");
        modo = 'error'; await pulsar(segunda);
        await esperar(() => conexion.evaluar("!document.getElementById('reintentarHistorial').hidden"), 'error sin saltos');
        const despues = await conexion.evaluar("({alto:document.getElementById('calendarioHistorial').getBoundingClientRect().height,top:document.getElementById('calendarioHistorial').getBoundingClientRect().top,scroll:scrollY,ancho:innerWidth,documento:document.documentElement.scrollWidth})");
        if (Math.abs(rectangulo.alto-despues.alto)>=1 || Math.abs(rectangulo.top-despues.top)>=1 || Math.abs(rectangulo.scroll-despues.scroll)>=1) await captura('fallo-salto-historial-'+ancho+'-'+tema);
        assert.ok(Math.abs(rectangulo.alto - despues.alto) < 1 && Math.abs(rectangulo.top - despues.top) < 1 && Math.abs(rectangulo.scroll - despues.scroll) < 1, 'Sin saltos con error ' + ancho + tema+' '+JSON.stringify({antes:rectangulo,despues}));
        assert.ok(despues.documento <= despues.ancho + 1);
        await conexion.evaluar("document.getElementById('reintentarHistorial').click()"); await listo(segunda);
        await captura('historial-fluido-' + ancho + '-' + tema);
        if ([390,1440].includes(ancho)) {
            await conexion.evaluar("window.scrollTo({top:0,behavior:'instant'})");
            const metricas=await conexion.enviar('Page.getLayoutMetrics');
            const total=metricas.cssContentSize;
            const imagen=await conexion.enviar('Page.captureScreenshot',{format:'png',captureBeyondViewport:true,
                clip:{x:0,y:0,width:total.width,height:total.height,scale:1}});
            fs.writeFileSync(path.join(carpeta,'historial-completo-'+ancho+'-'+tema+'.png'),Buffer.from(imagen.data,'base64'));
            if (ancho===390) {
                await captura('historial-inicio-390-'+tema);
                await conexion.evaluar("document.getElementById('graficoHistorial').scrollIntoView({block:'center',behavior:'instant'})");
                await captura('historial-grafico-390-'+tema);
                await conexion.evaluar("window.scrollTo({top:0,behavior:'instant'})");
            }
        }
    }
    assert.ok(solicitudes.includes('dia') && solicitudes.includes('mes'));
    assert.strictEqual(errores.length, 0, errores.join('; '));
    await conexion.enviar('Fetch.disable');
    // Sin JavaScript, los enlaces conservan un recorrido completo por GET.
    await conexion.enviar('Emulation.setScriptExecutionDisabled', {value: true});
    await conexion.enviar('Page.navigate', {url: origen + '/historial/?mes=' + mes + '&fecha=' + hoy});
    await esperar(() => conexion.evaluar("document.readyState==='complete' && !!document.getElementById('calendarioHistorial')"), 'HTML sin JS');
    const enlace = await conexion.evaluar("document.querySelector('a.mes-calendario').href");
    await conexion.enviar('Page.navigate', {url: enlace});
    await esperar(() => conexion.evaluar("document.readyState==='complete' && document.querySelector('[data-mes]').dataset.mes!==" + JSON.stringify(mes)), 'mes sin JS');
    await conexion.enviar('Emulation.setScriptExecutionDisabled', {value: false});
    console.log('OK historial: 7 barras por toque/teclado, None/0/parcial, cruce de anio, foco vigente, respuesta malformada, cancelacion y respuestas tardias, errores/reintento, Atras/Adelante, sin JS, 320/390/768/1440 y ambos temas. Solo SQLite desechable. Capturas: '+carpeta);
}

async function probarSesiones() {
    assert.strictEqual(origen, origenFicticio);
    const estado = () => conexion.evaluar(`fetch('/sesion/estado/',{cache:'no-store'}).then(async r=>({status:r.status,dato:await r.json()}))`);
    const listo = () => esperar(() => conexion.evaluar('!document.documentElement.classList.contains("sesion-verificando")'), 'sesión confirmada');
    const cerrarSesion = () => conexion.evaluar(`(async()=>{
        const t=document.querySelector('form[action$="/logout/"] [name=csrfmiddlewaretoken]').value;
        await fetch('/accounts/logout/',{method:'POST',headers:{'X-CSRFToken':t}});
    })()`);
    async function reabrirNavegador() {
        const anterior=navegador;
        await conexion.enviar('Browser.close'); conexion.ws.close();
        await esperar(()=>anterior.exitCode!==null,'cierre de Edge antes de reabrir');
        let puertoNuevo = null, salida = '';
        navegador=spawn('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',[
                '--headless=new','--disable-gpu','--disable-background-mode','--no-first-run','--no-default-browser-check',
                '--remote-debugging-port=0','--user-data-dir='+path.join(carpeta,'perfil'),'about:blank'],
                {windowsHide:true,stdio:['ignore','ignore','pipe']});
        navegador.stderr.on('data', valor => {
            salida += valor;
            const escucha = salida.match(/DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)\//);
            if (escucha) puertoNuevo = escucha[1];
        });
        const pestanas=await esperar(async()=>{
            // Leer el archivo anterior mientras Edge lo sustituye provocaba
            // WinError 0x20. Esperar su anuncio real, sin tocar el perfil.
            if (!puertoNuevo) return false;
            const lista=await(await fetch('http://127.0.0.1:'+puertoNuevo+'/json/list')).json();
            depuracion=puertoNuevo;
            return lista.some(p=>p.type==='page') ? lista : false;
        },'reapertura del perfil ficticio',40000);
        conexion=new CDP(pestanas.find(p=>p.type==='page').webSocketDebuggerUrl);
        await conexion.enviar('Page.enable');await conexion.enviar('Network.enable');
    }
    await entrar('22222222-2');await listo();
    let cookies=(await conexion.enviar('Network.getCookies')).cookies;
    assert.ok(cookies.find(c=>c.name==='agrokodit_sessionid')?.session, 'Sin recordar: cookie de sesión, no 24 horas');
    const cuentaA=(await estado()).dato.cuenta;
    await conexion.enviar('Network.setCookie',{name:'sessionid',value:'otra-aplicacion-ficticia',url:origen+'/'});
    await conexion.enviar('Network.setCookie',{name:'csrftoken',value:'csrf-ajeno-ficticio',url:origen+'/'});
    assert.strictEqual((await estado()).dato.cuenta,cuentaA,'Cookies de otro proyecto no cambian la sesión');
    await conexion.evaluar(`document.querySelector('[data-panel-enlace="qr"]').click()`);
    await esperar(()=>conexion.evaluar('!!document.querySelector("#miCodigoQR svg")'),'QR con sesión válida');
    const expiracion=await conexion.evaluar(`(async()=>{
        const t=document.querySelector('[name=csrfmiddlewaretoken]').value;
        return (await fetch('/__pruebas/sesion/caducar/',{method:'POST',headers:{'X-CSRFToken':t}})).status;
    })()`);
    assert.strictEqual(expiracion,200);
    const antesRegreso = await conexion.evaluar('window.AgroSesion.diagnostico().eventos.length');
    const rutaAntesRegreso = await conexion.evaluar('location.pathname + location.search');
    await conexion.evaluar(`document.dispatchEvent(new Event('visibilitychange'))`);
    assert.strictEqual(await conexion.evaluar('window.AgroSesion.diagnostico().eventos.length'), antesRegreso,
        'Un regreso ordinario reciente conserva la vigencia de 30 segundos');
    assert.strictEqual(await conexion.evaluar('location.pathname + location.search'), rutaAntesRegreso);
    assert.strictEqual((await estado()).status, 401, 'El servidor rechaza la sesión vencida aunque el sondeo ordinario no se repita');
    await conexion.evaluar("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))");
    await esperar(()=>conexion.evaluar('location.pathname==="/accounts/login/" && !!document.getElementById("formLogin")'),'sesión caducada lleva al login');
    assert.ok(await conexion.evaluar('!document.getElementById("miCodigoQR")'),'No queda QR privado incompleto');
    const historial=await conexion.enviar('Page.getNavigationHistory');
    const anterior=historial.entries.find(e=>new URL(e.url).pathname==='/' && e.id!==historial.entries[historial.currentIndex].id);
    if(anterior) {
        await conexion.enviar('Page.navigateToHistoryEntry',{entryId:anterior.id});
        await esperar(()=>conexion.evaluar('location.pathname==="/accounts/login/" && !document.getElementById("miCodigoQR")'),'Atrás tras caducidad');
    }
    await entrar('22222222-2',false,true);await listo();
    cookies=(await conexion.enviar('Network.getCookies')).cookies;
    const recordada=cookies.find(c=>c.name==='agrokodit_sessionid');
    assert.ok(recordada && !recordada.session && recordada.expires-Date.now()/1000<=86401);
    await reabrirNavegador();await ir('/');await listo();
    assert.strictEqual((await estado()).dato.cuenta,cuentaA,'Reapertura conserva sesión recordada válida');
    await cerrarSesion();await ir('/accounts/login/');
    await conexion.enviar('Page.reload');
    await esperar(()=>conexion.evaluar('!!document.getElementById("formLogin") && document.readyState==="complete"'),'recarga tras logout');
    assert.strictEqual((await estado()).status,401);
    // Nueva sesión sin recordar; comprobar reapertura real, sin borrar almacenamiento.
    await entrar('22222222-2');await listo();
    await reabrirNavegador();
    await conexion.enviar('Page.navigate',{url:origen+'/'});
    await esperar(()=>conexion.evaluar('document.readyState==="complete" && (!!document.getElementById("formLogin") || !!document.getElementById("contenidoAplicacion"))'),'reapertura sin recordar');
    const restauradaSinRecordar=(await estado()).status===200;
    console.log('Reapertura Edge sin recordar: '+(restauradaSinRecordar?'el navegador restauró una cookie de sesión; no es una autorización de 24 horas':'login, cookie de sesión no restaurada'));
    await entrar('22222222-2');await listo();
    // Cambiar de cuenta mediante otra pestaña real, conservando la página anterior.
    await conexion.evaluar("bootstrap.Offcanvas.getOrCreateInstance(document.getElementById('menuCuenta')).show()");
    await esperar(() => conexion.evaluar("document.getElementById('menuCuenta').classList.contains('show')"), 'menú privado abierto antes del cambio de cuenta');
    const vieja=conexion;
    const tab=await(await fetch('http://127.0.0.1:'+depuracion+'/json/new?'+encodeURIComponent(origen+'/'),{method:'PUT'})).json();
    const nueva=new CDP(tab.webSocketDebuggerUrl);
    await nueva.enviar('Page.enable');await nueva.enviar('Network.enable');
    conexion=nueva;await ir('/');await listo();await cerrarSesion();await ir('/accounts/login/');
    await conexion.evaluar(`document.querySelector('[name=username]').value='11111111-1';document.querySelector('[name=password]').value='AgroKODIT-demo-2026!';document.getElementById('formLogin').requestSubmit()`);
    await esperar(()=>conexion.evaluar('location.pathname==="/planillera/" && document.readyState==="complete"'),'cambio a Planillera');
    assert.ok(await vieja.evaluar("document.documentElement.classList.contains('sesion-verificando')"), 'La pestaña anterior queda protegida antes de volver a ella');
    assert.strictEqual(await vieja.evaluar("getComputedStyle(document.getElementById('contenidoAplicacion')).visibility"), 'hidden');
    assert.strictEqual(await vieja.evaluar("getComputedStyle(document.querySelector('#menuCuenta button')).visibility"), 'hidden', 'También se oculta el menú privado que estaba abierto');
    assert.ok(await vieja.evaluar("(()=>{const b=document.querySelector('#menuCuenta button');b.focus();return document.activeElement!==b;})()"), 'El teclado no puede usar los controles de la cuenta anterior');
    conexion=vieja;await conexion.enviar('Page.bringToFront');
    await conexion.evaluar('document.dispatchEvent(new Event("visibilitychange"))');
    await esperar(()=>conexion.evaluar('location.pathname==="/planillera/" && document.readyState==="complete"'),'página antigua reconoce nueva cuenta');
    await listo();assert.ok(await conexion.evaluar('!document.getElementById("miCodigoQR")'),'No se muestra el QR de la cuenta anterior');
    await vieja.enviar('Target.closeTarget', {targetId: tab.id});
    nueva.ws.close();
    for(const [usuario,destino] of [['88888888-8','/'],['12121212-9','/jefe-cuadrilla/'],['15151515-0','/recursos-humanos/']]) {
        await entrar(usuario);await listo();assert.strictEqual(await conexion.evaluar('location.pathname'),destino);
    }
    await cerrarSesion();await conexion.enviar('Page.navigate',{url:origen+'/pwa/mi-qr/'});
    await esperar(()=>conexion.evaluar('location.pathname==="/accounts/login/" && !!document.getElementById("formLogin")'),'carcasa QR online sin sesión llega al login');
    await probarPendientesEntreCuentas();
    console.log('OK sesiones: caducidad real SQLite, QR, cookies de otro proyecto, recordar/no recordar, cierre/reapertura Edge, logout, Atrás, recarga, cambio de cuenta en otra pestaña y cinco roles. Sin Atlas ni perfiles habituales.');
}

async function probarPendientesEntreCuentas() {
    const pendientes = () => conexion.evaluar(`new Promise(resolve=>{const r=indexedDB.open('agrokodit-jornada-v1');r.onsuccess=()=>{const db=r.result,q=db.transaction('pendientes').objectStore('pendientes').getAll();q.onsuccess=()=>{db.close();resolve(q.result);};};})`);
    let posts = 0;
    const contar = evento => {
        if (evento.method === 'Network.requestWillBeSent' && evento.params.request.method === 'POST'
                && new URL(evento.params.request.url).pathname === '/planillera/offline/sincronizar/') posts++;
    };
    await entrar('11111111-1', true); conexion.alEvento = contar;
    await esperar(() => conexion.evaluar("document.getElementById('preparacionVisible')?.textContent.includes('Listo para trabajar sin conexión') && navigator.serviceWorker.controller"), 'cuenta original preparada', 60000);
    await conexion.enviar('Network.emulateNetworkConditions', {offline: true, latency: 0, downloadThroughput: -1, uploadThroughput: -1});
    await esperar(() => conexion.evaluar('navigator.onLine === false'), 'desconexión del perfil ficticio');
    await conexion.evaluar("document.dispatchEvent(new Event('visibilitychange'))");
    await esperar(() => conexion.evaluar("document.getElementById('jornadaOffline')?.dataset.publica==='si' && document.querySelector('#id_trabajador option[value]:not([value=\"\"])')"), 'carcasa original preparada offline');
    assert.strictEqual((await pendientes()).length, 0);
    await buscarYSeleccionarTrabajador('99999999-9');
    await esperar(() => conexion.evaluar("!document.getElementById('botonRegistrarCosecha').disabled"), 'formulario offline listo para la entrega ficticia');
    await conexion.evaluar("document.getElementById('formRegistroCosecha').requestSubmit()");
    await esperar(async () => (await pendientes()).length === 1, 'pendiente de la cuenta original');
    const original = (await pendientes())[0], vieja = conexion;
    const target = await vieja.enviar('Target.createTarget', {url: 'about:blank'});
    const lista = await (await fetch('http://127.0.0.1:' + depuracion + '/json/list')).json();
    const nueva = new CDP(lista.find(p => p.id === target.targetId).webSocketDebuggerUrl);
    await nueva.enviar('Page.enable'); await nueva.enviar('Network.enable'); nueva.alEvento = contar;
    conexion = nueva; await ir('/mi-perfil/');
    await conexion.evaluar(`(async()=>{const t=document.querySelector('form[action$="/logout/"] [name=csrfmiddlewaretoken]').value;await fetch('/accounts/logout/',{method:'POST',headers:{'X-CSRFToken':t}});})()`);
    await ir('/accounts/login/');
    assert.ok(await vieja.evaluar("document.documentElement.classList.contains('sesion-verificando')"), 'Logout en otra pestaña bloquea también la carcasa anterior sin conexión');
    await conexion.evaluar("document.querySelector('[name=username]').value='31313131-9';document.querySelector('[name=password]').value='AgroKODIT-demo-2026!';document.getElementById('formLogin').requestSubmit()");
    await esperar(() => conexion.evaluar("location.pathname==='/planillera/' && document.readyState==='complete' && !!document.getElementById('contenidoAplicacion')"), 'segunda Planillera autenticada');
    const cuentaNueva = await conexion.evaluar('document.body.dataset.enviosCuenta');
    conexion = vieja;
    assert.deepStrictEqual((await pendientes())[0], original, 'Pendiente completo, firma y propietario conservados antes de reconectar');
    await conexion.enviar('Network.emulateNetworkConditions', {offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1});
    await conexion.enviar('Page.bringToFront');
    await esperar(() => conexion.evaluar(`location.pathname==='/planillera/' && document.readyState==='complete' && document.body.dataset.enviosCuenta===${JSON.stringify(cuentaNueva)} && !document.documentElement.classList.contains('sesion-verificando')`), 'página nueva validada con la segunda cuenta');
    await esperar(() => conexion.evaluar("document.getElementById('estadoJornada').textContent.includes('Pendientes: 0')"), 'contador de la segunda cuenta no incluye entregas ajenas');
    assert.deepStrictEqual(await pendientes(), [original], 'No borrar, modificar ni transferir el pendiente de la cuenta original');
    assert.strictEqual(posts, 0, 'Ningún POST de sincronización bajo la segunda identidad');
    nueva.ws.close();
    console.log('OK dos cuentas: logout, bloqueo offline, nueva Planillera, pendiente/firma/UUID/propietario intactos y cero POST de sincronización ajena.');
}

principal().catch(error => { console.error(error.stack); console.error('Archivos de prueba: ' + carpeta); process.exitCode = 1; }).finally(async () => {
    if (conexion) { try { await conexion.enviar('Browser.close'); } catch (error) {} conexion.ws.close(); }
    if (navegador) navegador.kill();
    if (servidor) servidor.kill();
    if (proxyPWA) proxyPWA.close();
});
