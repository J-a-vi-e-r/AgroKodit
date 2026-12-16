(() => {
    'use strict';
    const raiz = document.querySelector('.informes');
    const $ = selector => raiz.querySelector(selector);
    const formulario = $('#consulta'), salida = $('#salida'), aviso = $('#estado-rp');
    const visor = $('dialog'), marco = $('iframe'), reintentar = $('#reintentar');
    const niveles = Array.from(raiz.querySelectorAll('[data-nivel]'));
    const opciones = JSON.parse(document.getElementById('catalogo-rp').textContent);
    const origen = new URLSearchParams(location.search);
    const admin = raiz.dataset.admin === 'si', hoy = raiz.dataset.hoy;
    const desde = $('#desde'), hasta = $('#hasta'), detalle = $('[value=detallado]');
    const botones = Array.from(raiz.querySelectorAll('.rp-periodos button'));
    const dia = 86400000, tiempo = f => Date.parse(f + 'T00:00:00Z');
    const fecha = ms => new Date(ms).toISOString().slice(0, 10);
    const local = f => f.split('-').reverse().join('/');
    const ahora = tiempo(hoy), lunes = ahora - (new Date(ahora).getUTCDay()+6)%7*dia;
    const mes = tiempo(hoy.slice(0,8)+'01');
    const periodos = [[hoy,hoy],[fecha(ahora-dia),fecha(ahora-dia)],[fecha(lunes),hoy],
        [fecha(lunes-7*dia),fecha(lunes-dia)],[fecha(mes),hoy],
        [fecha(mes-dia).slice(0,8)+'01',fecha(mes-dia)]];
    const normal = texto => texto.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
    let ultimo, pendiente, objeto;
    function liberar() {
        marco.removeAttribute('src');
        $('dialog a').removeAttribute('href');
        if (objeto) URL.revokeObjectURL(objeto);
        objeto = null;
    }
    visor.addEventListener('close', liberar);
    $('dialog button').onclick = () => visor.close();

    function ocupado(valor) {
        for (const b of raiz.querySelectorAll('.rp-acciones button:not([type=reset]),#reintentar')) b.disabled = valor;
        aviso.classList.toggle('en-proceso', valor);
        salida.setAttribute('aria-busy',String(valor));
    }
    function invalidar() {
        const cambio = ultimo || pendiente;
        pendiente?.abort();
        pendiente = null;
        ocupado(false);
        aviso.textContent = cambio ? 'Los filtros cambiaron. Actualiza la consulta antes de generar el PDF.' : '';
        ultimo = null;
        salida.hidden = true;
        $('#espera').hidden = false;
        reintentar.hidden = true;
        if (visor.open) visor.close();
    }
    function validar() {
        if (!desde.value || !hasta.value) return 'Completa ambas fechas.';
        if (hasta.value > hoy || desde.value > hoy) return 'Elige fechas hasta hoy.';
        if (desde.value > hasta.value) return 'La fecha inicial debe ser anterior o igual a la final.';
        if (tiempo(hasta.value)-tiempo(desde.value) >= 31*dia) return 'El periodo admite hasta 31 días, incluidos ambos extremos.';
        if (!admin && niveles.length && !$('#cuadrilla').value) return 'Selecciona una cuadrilla autorizada.';
        return '';
    }
    function actualizar() {
        invalidar();
        const error = validar();
        $('#intervalo').textContent = error || local(desde.value)+' al '+local(hasta.value)+' · Hora de Santiago';
        if (admin) {
            detalle.disabled = !$('#cuadrilla').value;
            if (detalle.disabled) $('[value=resumido]').checked = true;
            $('#requisito').textContent = detalle.disabled ? 'Selecciona una cuadrilla para habilitar el informe detallado.' : '';
            $('#ambito').textContent = detalle.disabled ? 'Consulta el nivel más específico seleccionado.' :
                'Se consulta la cuadrilla completa, incluso si cambió de ubicación.';
        }
    }
    function periodo(i) {
        botones.forEach((b,j) => b.setAttribute('aria-pressed',String(i===j)));
        $('#fechas').hidden = i !== 6;
        $('#calendario').hidden = true;
        $('#abrir-cal').setAttribute('aria-expanded','false');
        $('#abrir-cal').hidden = i !== 6;
        if (periodos[i]) [desde.value,hasta.value] = periodos[i];
        actualizar();
    }
    desde.max = hasta.max = hoy;
    botones.forEach((b,i) => b.onclick = () => periodo(i));
    desde.oninput = hasta.oninput = actualizar;
    formulario.querySelectorAll('[name=modalidad]').forEach(b => b.onchange = actualizar);

    const indices = niveles.map(c => new Map(opciones[c.id].map(f => [f[0],f])));
    // Un enlace contextual puede traer solo la clave del nivel inferior.
    for (let i=niveles.length-1; i>0; i--) {
        const padre = indices[i].get(origen.get(niveles[i].id))?.[2];
        if (padre && !origen.has(niveles[i-1].id)) origen.set(niveles[i-1].id,padre);
    }
    function pertenece(fila, i) {
        for (let j=i-1;j>=0;j--) {
            const clave = fila?.[2];
            if (niveles[j].value && niveles[j].value !== clave) return false;
            fila = indices[j].get(clave);
        }
        return true;
    }
    function llenar(i, inicial = false) {
        const campo = niveles[i], busca = campo.previousElementSibling;
        const padre = niveles[i-1]?.value;
        const lista = opciones[campo.id].filter(f => pertenece(f,i));
        const elegido = inicial ? origen.get(campo.id) : campo.value;
        busca.hidden = lista.length < 12;
        if (busca.hidden) busca.value = '';
        const nombres = {predio:'Todos los predios',huerto:'Todos los huertos',cuartel:'Todos los cuarteles',cuadrilla:'Todas las cuadrillas'};
        const texto = admin ? nombres[campo.id] : 'Selecciona una cuadrilla';
        campo.replaceChildren(new Option(lista.length ? texto : 'Sin opciones disponibles',''));
        for (const [id,nombre,superior] of lista) {
            const contexto = superior && !padre ? indices[i-1].get(superior)?.[1] : '';
            const etiqueta = nombre + (contexto ? ' · '+contexto : '');
            if (id === elegido || normal(etiqueta).includes(normal(busca.value))) campo.add(new Option(etiqueta,id));
        }
        campo.value = Array.from(campo.options).some(o => o.value === elegido) ? elegido : '';
        if (!admin && lista.length === 1) campo.value = lista[0][0];
        campo.disabled = !lista.length;
    }
    niveles.forEach((campo,i) => {
        campo.previousElementSibling.oninput = () => llenar(i);
        campo.onchange = () => {
            for (let j=i+1; j<niveles.length; j++) {
                niveles[j].previousElementSibling.value = '';
                llenar(j);
            }
            actualizar();
        };
    });
    function iniciar(contexto) {
        niveles.forEach((campo,i) => { campo.previousElementSibling.value=''; campo.value=''; llenar(i, contexto); });
        $('[value=resumido]').checked = true;
        periodo(0);
        aviso.textContent = '';
        if (contexto && origen.has('desde')) {
            desde.value = origen.get('desde');
            hasta.value = origen.get('hasta') || desde.value;
            periodo(6);
        }
    }
    // El selector de Estadísticas está ligado a su modal y admite 366 días.
    // Aquí los campos siguen editables y la selección admite 31 días.
    window.calendarioAgro(desde, hasta, hoy, actualizar);
    iniciar(true);
    if ($('#regreso')?.pathname === '/planillera/' && origen.get('origen') === 'planilla') {
        const volver = new URL($('#regreso').href);
        volver.search = new URLSearchParams({pestana:'registros',fecha:desde.value,
            grupo:origen.get('cuadrilla') || '',cuadrilla:origen.get('cuadrilla') || origen.get('bines') || ''});
        $('#regreso').href=volver.href;
    } else if ($('#regreso') && origen.has('cuadrilla') && $('#cuadrilla')?.value && origen.has('seccion')) {
        const volver = new URL($('#regreso').href);
        volver.search = new URLSearchParams({cuadrilla:$('#cuadrilla').value,fecha:desde.value,
            seccion:origen.get('seccion') === 'registros' ? 'registros' : 'resumen'});
        $('#regreso').href=volver.href;
    }
    formulario.onreset = e => {e.preventDefault(); iniciar(false);};
    function mostrar(datos) {
        const lista = $('dl');
        const etiquetas = {Confirmadas:'Ganancias confirmadas', Provisionales:'Ganancias provisionales',
            Pendiente:'Asistencia pendiente', Presente:'Presentes', Ausente:'Ausentes'};
        if (!niveles.length) Object.assign(etiquetas,{Presente:'Días presente',Ausente:'Días ausente'});
        lista.replaceChildren();
        for (const [nombre,valor] of datos.cifras) {
            const par = document.createElement('div');
            for (const [tag,texto] of [['dt',etiquetas[nombre] || nombre],['dd',valor]]) {
                const el = document.createElement(tag);
                el.textContent = texto;
                par.append(el);
            }
            lista.append(par);
        }
        $('#avisos').replaceChildren(...datos.avisos.map(texto => {
            const el = document.createElement('p');
            el.textContent = texto;
            return el;
        }));
        aviso.textContent = datos.alcance+' · '+datos.periodo+(datos.vacio ? '. Sin producción registrada.' : '');
        $('#espera').hidden = true;
        salida.hidden = false;
        if (matchMedia('(max-width:1050px)').matches) $('.rp-resultado').scrollIntoView({block:'nearest'});
    }
    async function pedir(uso) {
        if (pendiente || (uso && !ultimo)) return;
        if (!$('#calendario').hidden) $('#abrir-cal').click();
        const error = validar();
        if (error) { aviso.textContent=error; $('#intervalo').scrollIntoView({block:'nearest'}); return; }
        const params = new URLSearchParams({desde:desde.value,hasta:hasta.value,modalidad:formulario.elements.modalidad.value});
        const nivel = niveles.filter(c => c.value).pop();
        if (nivel) params.set(nivel.id,nivel.value);
        const solicitud = new AbortController();
        pendiente = solicitud;
        ocupado(true);
        reintentar.hidden = true;
        if (!uso) {
            ultimo = null;
            salida.hidden = true;
            $('#espera').hidden = true;
        }
        aviso.textContent = uso ? 'Generando PDF…' : 'Consultando resultados…';
        if (aviso.getBoundingClientRect().top >= window.innerHeight || aviso.getBoundingClientRect().bottom < 0)
            aviso.scrollIntoView({block:'nearest'});
        try {
            const headers = uso ? {'X-Documento':uso,'X-Consulta':ultimo.firma} : {};
            const ruta = uso ? raiz.dataset.pdf : raiz.dataset.consulta;
            const r = await fetch(ruta+'?'+params, {headers, signal:solicitud.signal, cache:'no-store',redirect:'error'});
            if (pendiente !== solicitud) return;
            if (r.status===409 && uso) {
                invalidar();
                aviso.textContent='Los datos cambiaron. Vuelve a consultar los resultados.';
                return;
            }
            if (!r.ok) throw Error(r.status);
            if (!uso) {
                const datos = await r.json();
                if (pendiente !== solicitud) return;
                ultimo = datos;
                mostrar(datos);
            } else {
                const blob = await r.blob();
                if (pendiente !== solicitud) return;
                if (blob.type !== 'application/pdf') throw Error();
                aviso.textContent = ultimo.alcance+' · '+ultimo.periodo;
                const url = URL.createObjectURL(blob);
                if (uso==='vista') {
                    objeto = url;
                    $('dialog a').href = url;
                    marco.hidden = navigator.pdfViewerEnabled === false;
                    if (!marco.hidden) marco.src = url;
                    visor.showModal();
                } else {
                    const a=document.createElement('a');
                    a.href=url;
                    a.download='AgroKODIT-reporte.pdf';
                    a.click();
                    setTimeout(()=>URL.revokeObjectURL(url),10000);
                }
            }
        } catch (e) {
            if (pendiente !== solicitud) return;
            if (['403','404'].includes(e.message)) {
                ultimo=null;
                salida.hidden=true;
                aviso.textContent='El alcance ya no está disponible. Revisa tus permisos.';
                return;
            }
            aviso.textContent = 'No se pudo completar la solicitud. Comprueba la conexión y tu sesión.';
            reintentar.hidden = false;
            reintentar.onclick = () => pedir(uso);
        } finally {
            if (pendiente === solicitud) { pendiente=null; ocupado(false); }
        }
    }
    formulario.onsubmit = e => {e.preventDefault(); pedir();};
    $('#previa').onclick = () => pedir('vista');
    $('#descargar').onclick = () => pedir('descarga');
    window.addEventListener('pagehide', () => { invalidar(); liberar(); });
})();
