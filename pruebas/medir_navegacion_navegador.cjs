// Métricas de navegador reales, con datos ficticios y SQLite de localhost:8012.
const fs = require('node:fs');
const {iniciar, esperar} = require('./navegador_cdp.cjs');
const salida = process.argv[2];
if (!salida || fs.existsSync(salida)) throw Error('Indica una salida nueva.');
const mediana = datos => [...datos].sort((a,b)=>a-b)[Math.floor(datos.length/2)];
(async()=>{
    const navegador = await iniciar(), {cdp} = navegador;
    const resultados = {};
    try {
        await cdp.enviar('Network.enable'); await cdp.enviar('Performance.enable');
        await cdp.navegar('http://127.0.0.1:8012/accounts/login/');
        await cdp.evaluar("document.querySelector('[name=username]').value='88888888-8';document.querySelector('[name=password]').value='AgroKODIT-demo-2026!';document.getElementById('formLogin').requestSubmit()");
        await cdp.hasta("document.body.dataset.cuentaActiva==='si'");
        let llamadas = 0;
        cdp.on('Network.requestWillBeSent', e=>{if(new URL(e.request.url).pathname==='/sesion/estado/')llamadas++;});
        for(const ruta of ['/','/cuarteles/','/trabajadores/','/cuadrillas/']) {
            const muestras=[];
            for(let n=0;n<4;n++) {
                const inicio=llamadas;
                await cdp.navegar('http://127.0.0.1:8012'+ruta);
                await esperar(500);
                const dato = await cdp.evaluar(`(()=>{const n=performance.getEntriesByType('navigation')[0];return {
                    ttfb_ms:n.responseStart-n.requestStart,transferencia_ms:n.responseEnd-n.responseStart,
                    html_a_dom_ms:n.domContentLoadedEventEnd-n.responseEnd,
                    carga_ms:n.loadEventEnd-n.startTime,bytes:n.encodedBodySize}})()`);
                const metricas=Object.fromEntries((await cdp.enviar('Performance.getMetrics')).metrics.map(m=>[m.name,m.value]));
                dato.js_cpu_ms=(metricas.ScriptDuration||0)*1000;
                dato.layout_cpu_ms=((metricas.LayoutDuration||0)+(metricas.RecalcStyleDuration||0))*1000;
                dato.consultas_sesion=llamadas-inicio;
                if(n)muestras.push(dato);
            }
            resultados[ruta]=Object.fromEntries(Object.keys(muestras[0]).map(k=>[k,Math.round(mediana(muestras.map(m=>m[k]))*100)/100]));
            console.log(ruta,resultados[ruta]);
        }
        // Diez regresos breves, justo después de una página validada por Django.
        const inicio=llamadas;
        for(let i=0;i<10;i++) {await cdp.evaluar("document.dispatchEvent(new Event('visibilitychange'))");await esperar(2100);}
        const informe={entorno:'Edge real; SQLite ficticio en memoria; sin Atlas',resultados,
            diez_regresos_breves_consultas:llamadas-inicio,
            limite:'Tres muestras calientes. TTFB incluye el servidor local; HTML a DOM incluye esperas de recursos. No es rendimiento de Atlas.'};
        fs.writeFileSync(salida,JSON.stringify(informe,null,2),{flag:'wx'});
        console.log('Diez regresos breves, comprobaciones:',informe.diez_regresos_breves_consultas);
    } finally {await navegador.cerrar();}
})().catch(e=>{console.error(e);process.exitCode=1;});
