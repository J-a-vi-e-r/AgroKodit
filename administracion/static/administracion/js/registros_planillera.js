(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const dia = $('diaOperativo'), grupo = $('grupoRegistro'), persona = $('personaRegistro');
    const estado = $('estadoRegistros'), enlace = $('informePropio');
    const origen = new URLSearchParams(location.search);
    const normalizar = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    let datos, solicitud, ultima;
    if (origen.get('fecha')) dia.value = origen.get('fecha');
    const seleccion = $('seleccionCuadrilla');
    const panel = $('panelProduccionCuadrilla');
    const cargada = panel.dataset.grupo;
    let elegida = cargada;
    grupo.value = origen.get('pestana') === 'cuadrillas' && origen.get('cuadrilla')
        ? cargada : origen.get('grupo') ?? origen.get('cuadrilla') ?? '';
    if (!grupo.value) grupo.value = '';
    if (seleccion) {
        if (grupo.value) elegida = grupo.value;
        // El resumen, UUID y cierre pertenecen al panel completo servido por Django.
        $('cuadrillas-tab').addEventListener('show.bs.tab', evento => {
            if (!navigator.onLine || elegida === cargada) return;
            evento.preventDefault();
            const url = new URL(location.href);
            url.searchParams.set('pestana', 'cuadrillas');
            url.searchParams.set('cuadrilla', elegida);
            seleccion.form.dispatchEvent(new Event('consulta-cuadrilla', {bubbles: true}));
            location.assign(url);
        });
        function restaurarPanel() {
            seleccion.value = cargada;
            panel.inert = false;
        }
        window.addEventListener('pageshow', restaurarPanel);
        window.navigation?.addEventListener('navigateerror', restaurarPanel);
        seleccion.form.addEventListener('submit', () => {
            solicitud?.abort();
            panel.inert = true;
            for (const [name,value] of [['grupo',seleccion.value],['fecha',dia.value]]) {
                if (name === 'fecha' && !dia.dataset.explicita && dia.value === dia.max) continue;
                const input = seleccion.form.elements.namedItem(name) || document.createElement('input');
                input.type = 'hidden';
                input.name = name;
                input.value = value;
                seleccion.form.append(input);
            }
        });
    }

    function mostrar() {
        const url = new URL(location.href);
        if (dia.dataset.explicita || dia.value !== dia.max) url.searchParams.set('fecha',dia.value);
        else url.searchParams.delete('fecha');
        url.searchParams.set('grupo',grupo.value);
        if (elegida) url.searchParams.set('cuadrilla',elegida);
        history.replaceState(history.state,'',url);
        if (enlace) {
            const destino = new URL(enlace.href);
            destino.search = new URLSearchParams({desde:dia.value,hasta:dia.value,cuadrilla:grupo.value,
                origen:'planilla',bines:elegida});
            enlace.href = destino.href;
        }
        if (!datos) return;
        const filtro = normalizar(persona.value.trim());
        const filas = datos.filas.filter(f => (!grupo.value || f.grupo === grupo.value) &&
            normalizar(f.persona).includes(filtro));
        estado.textContent = (filas.length ? filas.length+(filas.length===1?' operación confirmada.':' operaciones confirmadas.') : 'Sin registros para estos filtros.') +
            (datos.trazabilidad ? '' : ' Sin trazabilidad solo se pueden verificar bines.');
        listar($('listaRegistros'), filas);
    }
    function listar(lista, filas) {
        lista.replaceChildren(...filas.map(f => {
            const li = document.createElement('li'), nombre = document.createElement('strong');
            nombre.textContent = f.persona || 'Bin completado';
            const hora = document.createElement('small');
            hora.textContent = (f.hora || 'Sin hora registrada')+' · '+f.nombre;
            const valor = document.createElement('span');
            valor.textContent = f.cantidad;
            li.append(nombre,hora,valor);
            return li;
        }));
    }
    async function consultar(reciente=false) {
        const lista = reciente ? $('listaReciente') : $('listaRegistros');
        const aviso = reciente ? lista : estado;
        const url = new URL($('misRegistros').dataset.url, location.origin);
        const control = new AbortController();
        if (reciente) {
            ultima?.abort();
            ultima = control;
        } else {
            solicitud?.abort();
            solicitud = control;
            datos = null;
            lista.replaceChildren();
            $('reintentarRegistros').hidden = true;
            if (!dia.checkValidity()) { aviso.classList.remove('en-proceso'); aviso.textContent='Elige una fecha hasta hoy.'; return; }
            url.searchParams.set('fecha',dia.value);
            mostrar();
        }
        aviso.classList.add('en-proceso');
        aviso.textContent='Consultando…';
        try {
            const respuesta = await fetch(url,{signal:control.signal,cache:'no-store',redirect:'error'});
            if (!respuesta.ok) throw Error();
            const resultado = await respuesta.json();
            if (control.signal.aborted) return;
            if (reciente) {
                const filas = resultado.filas.filter(f=>f.persona).slice(0,5);
                listar(lista,filas);
                if (!filas.length) aviso.textContent='Sin entregas con autoría comprobable hoy.';
            } else { datos=resultado; mostrar(); }
        } catch {
            if (control.signal.aborted) return;
            aviso.textContent='No se pudo consultar. Revisa tu conexión y sesión.';
            if (!reciente) $('reintentarRegistros').hidden=false;
        } finally {
            if ((reciente ? ultima : solicitud) === control) aviso.classList.remove('en-proceso');
        }
    }
    grupo.onchange = () => {
        if (grupo.value) elegida = grupo.value;
        mostrar();
    };
    persona.oninput = mostrar;
    function cambiarDia() {
        dia.dataset.explicita = 'si';
        consultar();
    }
    dia.onchange = cambiarDia;
    $('reintentarRegistros').onclick = () => consultar();
    $('recientes').ontoggle=()=>{if ($('recientes').open) consultar(true);};
    document.addEventListener('cosecha-confirmada',()=>{
        if ($('recientes').open) consultar(true);
        if ($('registros-panel').classList.contains('active')) consultar();
    });
    $('registros-tab').addEventListener('shown.bs.tab',()=>consultar());
    $('buscarGrupo')?.addEventListener('input', e=>{
        for (const o of $('seleccionCuadrilla').options)
            o.hidden=!normalizar(o.text).includes(normalizar(e.target.value));
    });
    window.calendarioAgro(dia, null, dia.max, cambiarDia);
})();
