// Formulario y scripts originales: Edge nuevo, servidor exclusivo localhost.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const readline=require('node:readline');
(async()=>{
  const entrada=readline.createInterface({input:process.stdin});
  const mensajes=entrada[Symbol.asyncIterator]();
  const cfg=JSON.parse((await mensajes.next()).value);
  const {iniciar}=require(path.join(cfg.raiz,'pruebas/navegador_cdp.cjs'));
  const navegador=await iniciar(),{cdp}=navegador;
  const resultado={documentos:[],post_crear:[],scripts:[],casos:[]};
  const aprobar=(c,n)=>{assert.ok(c,n);resultado.casos.push(n);};
  const click=async selector=>{
    const punto=await cdp.evaluar(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});
      e.scrollIntoView({block:'center',behavior:'instant'});const r=e.getBoundingClientRect();return{x:r.x+r.width/2,y:r.y+r.height/2}})()`);
    await cdp.enviar('Input.dispatchMouseEvent',{...punto,type:'mousePressed',button:'left',clickCount:1});
    await cdp.enviar('Input.dispatchMouseEvent',{...punto,type:'mouseReleased',button:'left',clickCount:1});
  };
  try {
    await cdp.enviar('Network.enable');
    await cdp.enviar('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Request'}]});
    cdp.on('Fetch.requestPaused',p=>{
      const u=new URL(p.request.url);
      const permitir=u.origin==='http://127.0.0.1:8012' ||
        (u.origin==='https://cdn.jsdelivr.net' && u.pathname.startsWith('/npm/bootstrap'));
      cdp.enviar(permitir?'Fetch.continueRequest':'Fetch.failRequest',
        permitir?{requestId:p.requestId}:{requestId:p.requestId,errorReason:'BlockedByClient'}).catch(()=>{});
    });
    cdp.on('Network.responseReceived',p=>{
      const u=new URL(p.response.url);
      if (p.type==='Document') resultado.documentos.push({ruta:u.pathname,estado:p.response.status});
      if (u.pathname==='/predios/crear/') resultado.post_crear.push(p.response.status);
      if (/\/(formato_rut|validaciones|login_seguro|envios_creacion)\.js$/.test(u.pathname))
        resultado.scripts.push({nombre:u.pathname.split('/').pop(),estado:p.response.status});
    });
    cdp.on('Network.requestWillBeSent',p=>{
      if(new URL(p.request.url).pathname==='/predios/crear/' && p.request.method==='POST')
        resultado.envios_crear=(resultado.envios_crear||0)+1;
      if(p.redirectResponse && new URL(p.redirectResponse.url).pathname==='/predios/crear/')
        resultado.post_crear.push(p.redirectResponse.status);
    });
    await cdp.navegar('http://127.0.0.1:8012/accounts/login/');
    await cdp.evaluar("document.getElementById('id_username').focus()");
    await cdp.enviar('Input.insertText',{text:cfg.usuario});
    await cdp.evaluar("document.getElementById('id_password').focus()");
    await cdp.enviar('Input.insertText',{text:cfg.clave});
    await click('#formLogin button[type=submit]');
    await cdp.hasta("location.pathname==='/' && document.readyState==='complete'");
    await cdp.navegar('http://127.0.0.1:8012/predios/');
    aprobar(resultado.documentos.at(-1).estado===200,'GET Predios vacio responde 200');
    await cdp.hasta("typeof bootstrap!=='undefined' && typeof bootstrap.Modal==='function'");
    await click('[data-bs-target="#modalNuevoPredio"]');
    await cdp.hasta("document.getElementById('modalNuevoPredio').classList.contains('show')");
    for (const [nombre,valor] of [['nombre','Predio FICTICIO Navegador'],['ubicacion','Ubicacion FICTICIA Ensayo']]){
      await cdp.evaluar(`document.querySelector('#modalNuevoPredio [name="${nombre}"]').focus()`);
      await cdp.enviar('Input.insertText',{text:valor});
    }
    const anteriores=resultado.documentos.filter(d=>d.ruta==='/predios/').length;
    await click('#modalNuevoPredio button[type=submit]');
    await cdp.hasta(`location.pathname==='/predios/' && document.readyState==='complete' &&
      performance.getEntriesByType('navigation')[0]?.type==='navigate'`);
    // Espera observable al documento posterior al POST; no se reenvia el formulario.
    for(let n=0;n<150 && resultado.documentos.filter(d=>d.ruta==='/predios/').length<=anteriores;n++)
      await new Promise(r=>setTimeout(r,80));
    aprobar(resultado.documentos.filter(d=>d.ruta==='/predios/').length>anteriores,'Se recibio el documento posterior al guardado');
    resultado.tras_guardar=resultado.documentos.at(-1).estado;
    await cdp.navegar('http://127.0.0.1:8012/predios/');
    resultado.reapertura=resultado.documentos.at(-1).estado;
    await cdp.captura(path.join(cfg.salida,'predios-reabierto.png'));
    aprobar(resultado.envios_crear===1 && resultado.post_crear.length===1 && resultado.post_crear[0]===302,'Un solo POST de creacion con redireccion 302');
    aprobar(resultado.tras_guardar===200 && resultado.reapertura===200,'Listado posterior y reapertura responden 200');
    aprobar(await cdp.evaluar("document.querySelectorAll('.card-title').length===1 && document.querySelector('.card-title').textContent.includes('Predio FICTICIO Navegador')"),'Una sola tarjeta del predio creado');
    resultado.estado='APROBADO';
  } finally {
    await cdp.captura(path.join(cfg.salida,'estado-final.png')).catch(()=>{});
    resultado.final=await cdp.evaluar("({ruta:location.pathname, usuario:document.querySelector('[name=username]')?.value, invalido:!!document.querySelector('.is-invalid'), errores:document.querySelector('#errorSesionLogin')?.textContent})").catch(()=>null);
    resultado.perfil=navegador.carpeta;
    fs.writeFileSync(path.join(cfg.salida,'navegador.json'),JSON.stringify(resultado,null,2));
    await navegador.cerrar();
    entrada.close();
  }
  console.log(JSON.stringify(resultado));
})().catch(e=>{console.error(e.stack);process.exitCode=1});
