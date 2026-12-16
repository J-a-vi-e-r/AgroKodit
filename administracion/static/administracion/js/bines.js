document.addEventListener('DOMContentLoaded', () => {
    'use strict';
    const porId = id => document.getElementById(id);
    const panel = porId('panelProduccionCuadrilla'), local = porId('capturaBinLocal');
    const form = document.querySelector('.formBinCuadrilla'), select = porId('grupoBinLocal');
    const modal = porId('revisionBin'), estado = porId('estadoBin'), aceptar = porId('aceptarBin');
    const lugar = g => [g.predio, g.huerto, g.cuartel].join(' / ');
    const hoy = () => new Intl.DateTimeFormat('es-CL', {timeZone:'America/Santiago',
        day:'2-digit', month:'2-digit', year:'numeric'}).format(new Date()).replaceAll('-', '/');
    let operacion, enviando = false, reintento, ultima, pendientes = [];
    function actualizar() {
        const grupos = AgroJornada.gruposBin();
        local.hidden = Boolean(panel && navigator.onLine);
        if (panel) panel.hidden = !local.hidden;
        const previo = select.value || panel?.dataset.grupo;
        select.replaceChildren(...grupos.map(g => new Option(g.nombre, g.id)));
        if (previo && !grupos.some(g => g.id === previo) && grupos.length)
            select.prepend(new Option('Selecciona otra cuadrilla', ''));
        if (previo) select.value = grupos.some(g => g.id === previo) ? previo : '';
        const grupo = grupos.find(g => g.id === select.value);
        select.disabled = !grupos.length;
        porId('nuevoBinLocal').disabled = !grupo || enviando || Boolean(reintento);
        porId('lugarBinLocal').textContent = grupo ? lugar(grupo) + ' · ' + hoy()
            : grupos.length ? 'Elige una cuadrilla autorizada para continuar.' : 'Sin cuadrillas abiertas preparadas. Actualiza los datos con conexión.';
        const propios = pendientes.filter(p => p.grupo === (local.hidden ? panel.dataset.grupo : select.value));
        porId('pendientesBin').textContent = propios.length ? 'Bines sin confirmar en este dispositivo: ' +
            propios.length + '. ' + (propios.find(p => p.error)?.error || '') : '';
    }
    function revisar() {
        if (modal.open || enviando || !PlazoAgro.vigente()) return;
        actualizar();
        const id = local.hidden ? panel.dataset.grupo : select.value;
        const grupo = AgroJornada.gruposBin().find(g => g.id === id);
        if ((!local.hidden && !grupo) || (local.hidden && (!form || form.elements.accion.disabled ||
            panel.dataset.fecha.split('-').reverse().join('/') !== hoy() ||
            (grupo && (grupo.nombre !== form.dataset.grupo || lugar(grupo) !== form.dataset.lugar))))) {
            estado.textContent = 'La jornada cambió. Actualiza los datos antes de registrar.'; return;
        }
        operacion = reintento || {grupo, id, dia:hoy(), online:navigator.onLine, uuid:crypto.randomUUID()};
        porId('nombreBin').textContent = grupo?.nombre || form.dataset.grupo;
        porId('detalleBin').textContent = (grupo ? lugar(grupo) : form.dataset.lugar) + ' · ' + hoy() +
            (navigator.onLine ? ' · Con conexión' : ' · Sin conexión. Quedará pendiente de sincronización.');
        aceptar.textContent = reintento ? 'Reintentar el mismo registro' : 'Confirmar registro';
        modal.showModal();
    }
    form?.addEventListener('submit', e => { e.preventDefault(); revisar(); });
    porId('nuevoBinLocal').addEventListener('click', revisar);
    porId('cancelarBin').addEventListener('click', () => modal.close());
    aceptar.addEventListener('click', async () => {
        if (!modal.open || enviando) return;
        modal.close();
        const op = operacion;
        if (!PlazoAgro.vigente() || (local.hidden && form.elements.accion.disabled) || op.online !== navigator.onLine || op.dia !== hoy() ||
            op.id !== (local.hidden ? panel.dataset.grupo : select.value)) {
            estado.textContent = 'Revisa de nuevo la jornada y la conexión.'; return;
        }
        enviando = true;
        modal.setAttribute('aria-busy', 'true');
        ultima = op.uuid;
        estado.classList.add('en-proceso');
        estado.textContent = 'Registrando bin…';
        try {
            if (op.grupo) {
                await AgroJornada.capturarBin(op.grupo, op.uuid);
                estado.textContent = 'Bin guardado en el dispositivo. Pendiente de confirmación.';
            } else {
                // Sin catálogo firmado, solo es posible el POST online del formulario original.
                const datos = new FormData(form);
                datos.set('accion','bin'); datos.set('confirmar_bin','si'); datos.set('entrega_uuid', op.uuid);
                reintento = op;
                const respuesta = await fetch(form.action, {method:'POST', body:datos,
                    headers:{'X-Requested-With':'XMLHttpRequest'}, redirect:'error'});
                const resultado = await respuesta.json();
                if (respuesta.status === 409) { reintento = null; estado.textContent = resultado.error; return; }
                if (!respuesta.ok || resultado.confirmado !== op.uuid) throw Error();
                reintento = null;
                estado.textContent = 'Bin confirmado.';
                document.dispatchEvent(new Event('cosecha-confirmada'));
            }
        } catch (error) {
            estado.textContent = reintento ? 'Sin confirmación. Reintenta el mismo registro antes de continuar.'
                : 'No se pudo guardar el bin. ' + error.message;
        } finally { estado.classList.remove('en-proceso'); enviando = false; modal.removeAttribute('aria-busy'); actualizar(); }
    });
    document.addEventListener('bin-confirmado', e => {
        pendientes = pendientes.filter(p => p.uuid !== e.detail);
        actualizar();
        if (ultima === e.detail) estado.textContent = 'Bin confirmado.';
    });
    document.addEventListener('bines-pendientes', e => { pendientes = e.detail; actualizar(); });
    document.addEventListener('catalogo-offline', actualizar);
    document.addEventListener('agro-bloqueo', () => {
        modal.close(); select.replaceChildren(); pendientes = []; operacion = null;
        porId('nombreBin').textContent = porId('detalleBin').textContent = porId('lugarBinLocal').textContent = '';
    });
    select.addEventListener('change', actualizar);
    porId('cuadrillas-tab').addEventListener('shown.bs.tab', actualizar);
    for (const evento of ['online','offline']) window.addEventListener(evento, () => { modal.close(); actualizar(); });
    actualizar();
});
