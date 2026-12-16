document.addEventListener('DOMContentLoaded', function () {
    const formulario = document.querySelector('.formBinCuadrilla');
    if (!formulario) return;
    // El registro se confirma en bines.js. Aquí solo se refresca la producción.
    const panel = document.getElementById('panelProduccionCuadrilla');
    if (!panel || !panel.dataset.resumenUrl) return;
    let consultando = false, sucio = true, ultimosPendientes = null, versionResumen = 0;
    function pendientesVisibles() {
        if (ultimosPendientes === null) return;
        panel.querySelectorAll('[data-resumen-pendientes]').forEach(nodo => { nodo.textContent = String(ultimosPendientes); });
    }
    document.addEventListener('jornada-pendientes', evento => { ultimosPendientes = evento.detail.porCuadrilla ?? evento.detail.pendientes; pendientesVisibles(); });
    async function actualizar() {
        if (consultando || !navigator.onLine || !sucio) return;
        consultando = true;
        const versionConsultada = versionResumen;
        const abortar = new AbortController(), reloj = setTimeout(() => abortar.abort(), 10000);
        let recibido = false;
        const aviso = document.getElementById('avisoResumenCuadrilla');
        try {
            const respuesta = await fetch(panel.dataset.resumenUrl, {signal: abortar.signal, credentials: 'same-origin', cache: 'no-store', headers: {'Accept': 'application/json'}});
            if (!respuesta.ok || respuesta.redirected) throw new Error('No se pudo actualizar');
            const datos = await respuesta.json();
            if (versionConsultada !== versionResumen) { recibido = true; return; }
            if (datos.cerrada) formulario.querySelector('[value="bin"]').disabled = true;
            const detalle = document.getElementById('detalleProduccionCuadrilla');
            const abiertos = Array.from(detalle.querySelectorAll('details')).map(d => d.open);
            document.getElementById('indicadoresCuadrilla').innerHTML = datos.indicadores;
            detalle.innerHTML = datos.detalle;
            detalle.querySelectorAll('details').forEach((d, i) => { d.open = Boolean(abiertos[i]); });
            pendientesVisibles(); aviso.textContent = ''; sucio = versionResumen !== versionConsultada; recibido = true;
        } catch (error) { aviso.textContent = 'No se pudo actualizar el resumen. Se conserva la última información mostrada.'; }
        finally {
            clearTimeout(reloj); consultando = false;
            if (recibido && sucio && document.getElementById('cuadrillas-panel').classList.contains('active')) setTimeout(actualizar, 0);
        }
    }
    document.addEventListener('cosecha-confirmada', () => {
        sucio = true;
        versionResumen++;
        if (document.getElementById('cuadrillas-panel').classList.contains('active')) actualizar();
    });
    document.getElementById('cuadrillas-tab').addEventListener('shown.bs.tab', actualizar);
});
