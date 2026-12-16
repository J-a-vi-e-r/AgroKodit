(() => {
    const form = document.getElementById('cierres');
    const revisar = form.querySelector('#revisar');
    if (!revisar) return;
    const todas = form.querySelector('#todas');
    const opciones = [...form.querySelectorAll('[name=jornada]')];
    const ventana = form.querySelector('.modal');
    const modal = bootstrap.Modal.getOrCreateInstance(ventana);
    const progreso = form.querySelector('#progresoCierre');
    const aceptar = ventana.querySelector('[type=submit]');
    const balance = form.querySelector('#balanceCierre');
    let seleccion = [], ocupado = false, verificado = false;

    // Consultar solo si hay operaciones de la fecha y cuadrilla, sin mostrar datos de otras cuentas.
    function pendientes() {
        return new Promise((resolve, reject) => {
            const abrir = indexedDB.open('agrokodit-jornada-v1');
            let vacia = false;
            abrir.onupgradeneeded = () => { vacia = true; abrir.transaction.abort(); };
            abrir.onerror = () => vacia ? resolve([]) : reject();
            abrir.onblocked = () => reject();
            abrir.onsuccess = () => {
                const db = abrir.result;
                try {
                    const tx = db.transaction('pendientes');
                    const lectura = tx.objectStore('pendientes').getAll();
                    tx.oncomplete = () => resolve(lectura.result);
                    tx.onabort = () => reject();
                } catch { reject(); } finally { db.close(); }
            };
        });
    }
    const dia = fecha => new Intl.DateTimeFormat('sv-SE',{timeZone:'America/Santiago'}).format(new Date(fecha));
    async function libres(grupos) {
        const filas = await pendientes();
        return !filas.some(p => p.acuse_uuid !== p.uuid && dia(p.fecha) === form.dataset.dia &&
            (!p.cuadrilla || grupos.some(g => g.dataset.grupo === p.cuadrilla)));
    }
    function actualizar() {
        const disponibles = opciones.filter(c => !c.disabled);
        const n = disponibles.filter(c => c.checked).length;
        todas.disabled = ocupado || !disponibles.length;
        todas.checked = n > 0 && n === disponibles.length;
        todas.indeterminate = n > 0 && n < disponibles.length;
        revisar.disabled = ocupado || !n || !navigator.onLine;
        revisar.textContent = 'Revisar selección ('+n+')';
        aceptar.disabled = ocupado || !verificado || !navigator.onLine || !form.checkValidity() ||
            (form.elements.motivo && !form.elements.motivo.value.trim());
    }
    todas.onchange = () => { for (const c of opciones) if (!c.disabled) c.checked = todas.checked; actualizar(); };
    // El evento input precede a change. No recalcular la casilla maestra antes de aplicarla.
    form.oninput = evento => { if (evento.target !== todas) actualizar(); };
    window.addEventListener('offline', () => { balance.textContent='Necesitas conexión para cerrar.'; actualizar(); });
    window.addEventListener('online', () => {
        if (balance.textContent === 'Necesitas conexión para cerrar.') balance.textContent = '';
        actualizar();
    });
    ventana.addEventListener('hide.bs.modal', e => { if (ocupado) e.preventDefault(); });
    revisar.onclick = async () => {
        const actual = seleccion = opciones.filter(c => c.checked && !c.disabled);
        verificado = false;
        ventana.querySelectorAll('input[type=checkbox]').forEach(c => c.checked=false);
        form.querySelector('#seleccionCierre').textContent = 'Jornadas a cerrar ('+actual.length+')';
        form.querySelector('#detalleSeleccion').replaceChildren(...actual.map(c => {
            const tarjeta = c.closest('article');
            const detalle = document.createElement('li');
            detalle.textContent = [c.dataset.nombre, tarjeta.querySelector('[data-operaciones]').textContent,
                tarjeta.querySelector('[data-produccion]').textContent].join(' · ');
            return detalle;
        }));
        progreso.textContent='Comprobando pendientes…';
        actualizar();
        modal.show();
        try {
            const ok = await libres(actual);
            if (actual !== seleccion) return;
            verificado = ok;
            progreso.textContent = ok ? '' : 'Hay operaciones pendientes en este dispositivo. Sincroniza antes de cerrar.';
        } catch { progreso.textContent='No se pudieron verificar los pendientes locales.'; }
        actualizar();
    };
    async function cerrar(c) {
        if (!navigator.onLine || dia(Date.now()) !== form.dataset.dia || !await libres([c]))
            throw Error('Revisa la fecha, la conexión y los pendientes.');
        const datos = new FormData(form);
        datos.delete('jornada');
        datos.set('revision',c.value);
        datos.set('pendientes_dispositivo','0');
        const control = new AbortController();
        const reloj = setTimeout(()=>control.abort(),45000);
        try {
            const r = await fetch(c.dataset.url,{method:'POST',body:datos,signal:control.signal,redirect:'error',cache:'no-store'});
            if (r.status === 403) throw Error('Sin permiso para cerrar esta jornada.');
            const d = await r.json();
            if (!r.ok || d.cerrada !== true || d.cuadrilla !== c.dataset.grupo || d.fecha !== form.dataset.dia)
                throw Error(d.error || 'Actualiza para verificar el cierre.');
            return d;
        } finally { clearTimeout(reloj); }
    }
    form.onsubmit = async e => {
        e.preventDefault();
        if (ocupado || !ventana.classList.contains('show') || aceptar.disabled || !seleccion.length) return;
        ocupado = true;
        progreso.classList.add('en-proceso');
        ventana.querySelector('[data-bs-dismiss]').disabled = true;
        actualizar();
        let n = 0;
        for (const [i,c] of seleccion.entries()) {
            progreso.textContent = 'Cerrando jornada '+(i+1)+' de '+seleccion.length+' · '+c.dataset.nombre;
            const aviso = c.closest('article').querySelector('[role=status]');
            try {
                const ejecutar = () => cerrar(c);
                const d = await (navigator.locks ? navigator.locks.request('agrokodit-captura-cierre', ejecutar) : ejecutar());
                c.checked = false;
                c.disabled = true;
                c.parentElement.hidden = true;
                const importe = c.closest('article').querySelector('[data-importes]');
                if (importe) importe.textContent = importe.textContent.replace('Provisionales', 'Confirmadas');
                aviso.textContent = 'Cerrada. '+(d.aviso || '');
                if (d.pdf_url) {
                    const a = document.createElement('a');
                    a.href=d.pdf_url; a.textContent='PDF del cierre'; a.className='btn btn-outline-success';
                    aviso.append(a);
                }
                n++;
            } catch (error) {
                aviso.textContent = error.constructor === Error ? error.message : 'Sin confirmación. Actualiza el estado antes de reintentar.';
            }
        }
        balance.textContent = 'Cierres confirmados: '+n+' de '+seleccion.length+'. '+(n < seleccion.length ? 'Revisa cada cuadrilla.' : '');
        ocupado = verificado = false;
        progreso.classList.remove('en-proceso');
        ventana.querySelector('[data-bs-dismiss]').disabled=false;
        modal.hide();
        actualizar();
    };
    actualizar();
})();
