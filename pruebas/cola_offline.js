// Ejecutar en un origen local desechable con IndexedDB real y HTTP simulado.
async function medirCola(codigo, cantidades) {
    if (location.hostname !== '127.0.0.1' || document.body.children.length) throw Error('Requiere página local vacía');
    const verificar = (ok, motivo) => { if (!ok) throw Error(motivo); };
    const ids = 'entregasPendientes conexionVisible preparacionVisible estadoJornada contadorPendientes panelProduccionCuadrilla sinPendientes avisoOtrasCuentas revisarOpciones diagnosticoJornada listaPendientes diagnosticosPendientes prepararJornada sincronizarEntregas confirmacionesEntregas diagnosticoSincronizacion';
    for (const id of ids.split(' ')) document.body.append(Object.assign(document.createElement('div'), {id}));
    window.PlazoAgro = {vigente: () => true, marca: 'local'};
    // Cargar después de DOMContentLoaded y utilizar un nombre único, nunca la base de la aplicación.
    verificar(codigo.includes("'agrokodit-jornada-v1'"), 'Base de prueba sin aislar');
    const prueba = new Function(codigo.replace("'agrokodit-jornada-v1'", JSON.stringify('ensayo-'+crypto.randomUUID()))
        .replace(/\}\)\(\);\s*$/, `
        propietario = 'local'; diaPantalla = hoyChile();
        ui = {dataset:{estado:'/estado',sincronizar:'/enviar'}};
        mensaje = document.createElement('div'); selector = {value:''};
        paquete = {propietario,marca:'local',firma:'local',jornada:{propietario,intervalo:60,
            hasta:new Date(Date.now()+3600000).toISOString(),regla_autorizacion:2,
            trabajadores:[{qr:'otro',cuartel_id:1}],cuarteles_autorizados:[1],fecha_operativa:diaPantalla,
            desde:new Date(Date.now()-3600000).toISOString(),
            cuadrillas:[{id:'g',nombre:'Robles',control_bin:'firmado'},{id:'x',cerrada:true}]}};
        Object.assign(document.getElementById('panelProduccionCuadrilla').dataset,{grupo:'g',fecha:diaPantalla});
        window.ensayoCola = {sincronizar,todos,comprobarSesion,agregar:e=>guardarEnCola(e,paquete),capturar:e=>guardarPendiente(e,paquete),
            cargar:filas=>transaccion('pendientes','readwrite',s=>filas.forEach(e=>s.add(e)))};
    })();`));
    prueba();
    const cola = window.ensayoCola;
    const indicador = document.getElementById('entregasPendientes');
    let lecturas=0, filas=0, enviados=[], responder, sesiones=0;
    const anterior=IDBObjectStore.prototype.getAll;
    IDBObjectStore.prototype.getAll=function(...args) {
        if (this.name==='pendientes') lecturas++;
        return anterior.apply(this,args);
    };
    const lista=document.getElementById('listaPendientes');
    new MutationObserver(cambios=>cambios.forEach(c=>filas+=c.addedNodes.length)).observe(lista,{childList:true});
    window.fetch=async (url,op)=>{
        if(url==='/estado') sesiones++;
        if(url==='/estado') return Response.json({propietario:'local',csrf:'prueba'});
        verificar(url==='/enviar','Destino inesperado');
        verificar(indicador.getAttribute('aria-busy')==='true','Envío sin indicador de sincronización');
        const e=JSON.parse(op.body);
        enviados.push(e.uuid);
        return responder ? responder(e) : Response.json({confirmado:e.uuid});
    };
    const crear=i=>({uuid:crypto.randomUUID(),propietario:'local',qr:'qr'+i%30,nombre:'Persona '+i,
        fecha:new Date(Date.now()-3600000+i*3000).toISOString(),cantidad:1,cuadrilla:'g',firma:'x'.repeat(5500)});
    const ajena={...crear(0),propietario:'ajena'};
    await cola.cargar([ajena]);
    const resultados=[];
    for(const n of cantidades){
        const datos=Array.from({length:n},(_,i)=>crear(i));
        await cola.cargar(datos);
        lecturas=filas=0; enviados=[];
        const inicio=performance.now();
        await cola.sincronizar();
        verificar(!indicador.hasAttribute('aria-busy'),'Indicador activo después del envío');
        resultados.push({n,ms:Math.round(performance.now()-inicio),lecturas,filas});
        verificar(enviados.join()===datos.map(e=>e.uuid).join(),'Orden o UUID');
        verificar((await cola.todos()).length===1 && !lista.children.length,'Limpieza');
    }
    const [fallida,buena,nueva]=[crear(1),crear(2),{...crear(3),qr:'otro',cuadrilla:null}];
    await cola.cargar([fallida,buena]);
    responder=async e=>{
        if(e.uuid===fallida.uuid){
            await cola.agregar(nueva);
            return Response.json({confirmado:'incorrecto'});
        }
        return Response.json({confirmado:e.uuid});
    };
    await cola.sincronizar();
    const quedan=await cola.todos();
    verificar(quedan.length===3 && [ajena,nueva,fallida].every(e=>quedan.some(p=>p.uuid===e.uuid && p.fecha===e.fecha && p.firma===e.firma)),'Acuse incorrecto o captura concurrente');
    responder=null;
    await cola.sincronizar();
    verificar((await cola.todos()).map(e=>e.uuid).join()===ajena.uuid,'Aislamiento');
    verificar(resultados.every(r=>r.lecturas<=4 && r.filas===r.n),'Lecturas o filas repetidas');
    const acusada=crear(4);
    await cola.cargar([{...acusada,acuse_uuid:acusada.uuid}]);
    enviados=[];
    await cola.sincronizar();
    verificar(!enviados.length && (await cola.todos()).length===1,'Acuse previo reenviado');
    const origen=crear(6), adicional={...crear(100),qr:'otro',cuadrilla:null};
    await cola.cargar([origen]);
    responder=async e=>{
        if(e.uuid===origen.uuid) await cola.capturar(adicional);
        return Response.json({confirmado:e.uuid});
    };
    await cola.sincronizar();
    for(let i=0;i<100 && (await cola.todos()).length>1;i++) await new Promise(r=>setTimeout(r,20));
    verificar(enviados.join()===[origen.uuid,adicional.uuid].join() && (await cola.todos()).length===1,
        'Captura durante la sincronización');
    verificar(document.getElementById('contadorPendientes').textContent==='0','Contador desactualizado');
    const inicioSesiones=sesiones;
    await Promise.all([cola.comprobarSesion(),cola.comprobarSesion()]);
    verificar(sesiones===inicioSesiones+1,'Lecturas de sesión simultáneas duplicadas');
    await cola.comprobarSesion();
    verificar(sesiones===inicioSesiones+2,'Sesión reutilizada tras finalizar la consulta');
    const perdida=crear(7);
    await cola.cargar([perdida]);
    enviados=[];
    responder=()=>{throw new TypeError('Respuesta perdida');};
    await cola.sincronizar();
    verificar((await cola.todos()).some(e=>e.uuid===perdida.uuid && e.fecha===perdida.fecha),'Se perdió el pendiente');
    responder=null;
    await cola.sincronizar();
    verificar(enviados.join()===[perdida.uuid,perdida.uuid].join(),'El reintento cambió de UUID');
    for (const id of ['avisoJornada','textoAvisoJornada'])
        document.body.append(Object.assign(document.createElement('div'),{id}));
    window.bootstrap={Toast:{getOrCreateInstance:()=>({show(){}})}};
    const grupos=AgroJornada.gruposBin(), clave=crypto.randomUUID(), aporte=crear(8);
    verificar(grupos.length===1 && grupos[0].id==='g','Disponibilidad de bines');
    Object.defineProperty(navigator,'onLine',{value:false, configurable:true});
    await cola.cargar([aporte]);
    await AgroJornada.capturarBin(grupos[0],clave);
    const capturado=(await cola.todos()).find(p=>p.uuid===clave);
    verificar(capturado.tipo==='bin' && capturado.cuadrilla==='g','Bin local');
    delete navigator.onLine;
    enviados=[];
    responder=e=>{
        if(e.uuid===clave) {
            verificar(e.tipo==='bin' && e.cuadrilla==='g' && e.fecha===capturado.fecha,'Identidad del bin');
            throw new TypeError('Respuesta perdida');
        }
        return Response.json({confirmado:e.uuid});
    };
    await cola.sincronizar();
    verificar(enviados.join()===[aporte.uuid,clave].join(),'Orden de operaciones mixtas');
    verificar((await cola.todos()).some(p=>p.uuid===clave),'Bin incierto eliminado');
    responder=null;
    await cola.sincronizar();
    verificar(enviados.join()===[aporte.uuid,clave,clave].join() && (await cola.todos()).length===1,'Reintento de bin');
    verificar(document.getElementById('textoAvisoJornada').textContent==='Sincronización completada.',
        'El aviso contradice el acuse del bin');
    const bloqueada=crear(8);
    await cola.cargar([bloqueada]);
    window.PlazoAgro.vigente=()=>false;
    verificar(!AgroJornada.gruposBin().length,'Bines tras vencimiento');
    enviados=[];
    await cola.sincronizar();
    verificar(!enviados.length && (await cola.todos()).some(e=>e.uuid===bloqueada.uuid),'Sesión vencida');
    return resultados;
}
