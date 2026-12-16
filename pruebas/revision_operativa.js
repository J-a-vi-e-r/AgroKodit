// Ejecutar en un origen local vacío y desechable, con los scripts de la aplicación como texto.
async function probarRevision(scripts) {
    const verificar = (ok, caso) => { if (!ok) throw Error(caso); };
    const cargar = (nombre, datos={}) => {
        const script = document.createElement('script');
        Object.assign(script.dataset, datos);
        script.textContent = scripts[nombre];
        document.body.append(script);
    };
    const $ = id => document.getElementById(id);
    const enviar = form => !form.dispatchEvent(new SubmitEvent('submit', {
        bubbles:true, cancelable:true, submitter:form.querySelector('button')
    }));
    const pausa = () => new Promise(resolve => setTimeout(resolve, 20));
    document.body.innerHTML = `
        <form id="formNota" data-grupo="g"><input type="hidden" name="version"><textarea name="texto">Anterior</textarea>
        <input name="fecha" value="2026-12-16"><button value="guardar"></button><button value="retirar"></button></form>
        <button id="abrirNota">Abrir</button><button id="cancelarNota"></button><p id="cuentaNota"></p>
        <p id="lecturaNota"></p><p id="estadoNota"></p>
        <form id="tarifa" data-envio-creacion="tradicional"><button></button></form>
        <div id="gestionInvitaciones"><form id="formInvitacion" data-envio-creacion="tradicional">
        <input name="rut"><button></button></form></div>
        <form id="registroInvitacion"><input name="password1"><input name="password2"></form>
        <form id="salir" action="/salir"><button></button></form>`;
    cargar('envios_creacion');
    cargar('observaciones');
    cargar('invitaciones');
    cargar('registro_invitacion');
    document.dispatchEvent(new Event('DOMContentLoaded'));
    const registro = $('registroInvitacion');
    registro.elements.password1.value = 'primera';
    registro.elements.password2.value = 'otra';
    registro.elements.password2.dispatchEvent(new Event('input'));
    verificar(!registro.checkValidity() && $('errorRepeticion').textContent, 'claves distintas');
    registro.elements.password2.value = 'primera';
    registro.elements.password2.dispatchEvent(new Event('input'));
    verificar(registro.checkValidity(), 'claves corregidas');
    verificar(!enviar($('tarifa')) && enviar($('tarifa')), 'doble envío de tarifa');
    let posts = 0;
    window.fetch = async () => {
        posts++;
        return new Response('<div id="gestionInvitaciones"><textarea id="codigoInvitacion">muestra</textarea><button id="copiarCodigoInvitacion"></button></div>');
    };
    enviar($('formInvitacion'));
    enviar($('formInvitacion'));
    await pausa();
    verificar(posts === 1 && $('codigoInvitacion')?.value === 'muestra' && !location.href.includes('muestra'), 'emisión');
    const nota = $('formNota'), campo = nota.elements.texto;
    const avisa = () => !window.dispatchEvent(new Event('beforeunload',{cancelable:true}));
    campo.value = 'Texto nuevo';
    campo.dispatchEvent(new Event('input'));
    verificar(avisa(), 'abandono');
    window.fetch = async () => new Response('{"ok":false}',{status:409});
    enviar(nota);
    await pausa();
    verificar(avisa() && !campo.readOnly && campo.value === 'Texto nuevo', 'conflicto');
    window.fetch = async () => { posts++; return new Response('{"ok":true,"version":2,"texto":"Texto nuevo","momento":"hoy"}'); };
    enviar(nota);
    enviar(nota);
    await pausa();
    verificar(nota.elements.version.value === '2' && $('lecturaNota').textContent.includes('Texto nuevo') &&
        $('estadoNota').textContent === 'Observación guardada.', 'versión aceptada');
    verificar(posts === 2 && !avisa() && campo.value === 'Texto nuevo' &&
        $('cuentaNota').textContent === '11 / 500', 'acuse de nota');
    document.body.insertAdjacentHTML('beforeend', `
        <div id="panelProduccionCuadrilla" data-grupo="uno">
        <form><select name="cuadrilla" id="seleccionCuadrilla"><option>uno</option><option>dos</option></select></form></div>
        <select id="grupoRegistro"><option value="">Todas</option><option>uno</option><option>dos</option></select>
        <input id="diaOperativo" type="date" max="2026-12-16" value="2026-12-16">
        <input id="personaRegistro"><div id="estadoRegistros"></div><div id="listaRegistros"></div>
        <div id="misRegistros" data-url="/registros"></div><div id="cuadrillas-tab"></div>
        <div id="registros-tab"></div><div id="recientes"></div><button id="reintentarRegistros"></button>
        <a id="informePropio" href="/reportes"></a>`);
    history.replaceState(null,'','?pestana=registros&cuadrilla=uno');
    window.calendarioAgro = () => {};
    cargar('registros_planillera');
    const grupo = $('grupoRegistro');
    verificar(grupo.value === 'uno', 'selección inicial');
    let responder;
    window.fetch = () => new Promise(resolve => responder = resolve);
    $('registros-tab').dispatchEvent(new Event('shown.bs.tab'));
    grupo.value = 'dos';
    grupo.dispatchEvent(new Event('change'));
    responder(new Response('{"filas":[],"trazabilidad":true}'));
    await pausa();
    verificar(new URL(location.href).searchParams.get('cuadrilla') === 'dos' &&
        $('informePropio').href.includes('cuadrilla=dos') && $('seleccionCuadrilla').value === 'uno',
        'la respuesta tardía conserva la selección y no manipula el formulario previo');
    cargar('plazo',{marca:'prueba',fin:new Date(Date.now()+7200000).toISOString(),logout:'/salir',login:'/login'});
    verificar(window.PlazoAgro.vigente() && !enviar($('salir')), 'salida online');
    document.dispatchEvent(new Event('visibilitychange'));
    verificar(!window.PlazoAgro.vigente() && $('accesoBloqueado').textContent === 'Cerrando sesión…', 'sin pantalla intermedia');
    window.dispatchEvent(new Event('pageshow'));
    verificar($('accesoBloqueado')?.textContent.includes('No se pudo confirmar'), 'salida interrumpida');
    return 'Contraseñas, tarifa, invitación, observación, cierre y retorno correctos';
}
