(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const dia = $('diaOperativo'), grupo = $('grupoRegistro'), persona = $('personaRegistro');
    const estado = $('estadoRegistros'), enlace = $('informePropio');
    const origen = new URLSearchParams(location.search);
    const normalizar = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    let datos, solicitud, ultima;
    if (origen.get('fecha')) dia.value = origen.get('fecha');
    grupo.value = origen.get('grupo') || origen.get('cuadrilla') || '';
    if (!grupo.value) grupo.value = '';
    const seleccion = $('seleccionCuadrilla');
    if (seleccion) {
        seleccion.form.addEventListener('submit', () => {
            for (const [name,value] of [['grupo',grupo.value],['fecha',dia.value]]) {
                const input = document.createElement('input');
                input.type = 'hidden';
                input.name = name;
                input.value = value;
                seleccion.form.append(input);
            }
        });
    }

    function mostrar() {
        const url = new URL(location.href);
        url.searchParams.set('fecha',dia.value);
        url.searchParams.set('grupo',grupo.value);
        history.replaceState(history.state,'',url);
        if (enlace) {
            const destino = new URL(enlace.href);
            destino.search = new URLSearchParams({desde:dia.value,hasta:dia.value,cuadrilla:grupo.value,
                origen:'planilla',bines:$('seleccionCuadrilla')?.value || ''});
            enlace.href = destino.href;
        }
        if (!datos) return;
        const filtro = normalizar(persona.value.trim());
        const filas = datos.filas.filter(f => (!grupo.value || f.grupo === grupo.value) &&
            normalizar(f.persona).includes(filtro));
        estado.textContent = (filas.length ? filas.length+' operaciones confirmadas.' : 'Sin registros para estos filtros.') +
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
            if (!dia.checkValidity()) { aviso.textContent='Elige una fecha hasta hoy.'; return; }
            url.searchParams.set('fecha',dia.value);
            mostrar();
        }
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
        }
    }
    grupo.onchange=persona.oninput=mostrar;
    dia.onchange=$('reintentarRegistros').onclick=()=>consultar();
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
    window.calendarioAgro(dia, null, dia.max, ()=>consultar());
})();
