(() => {
    'use strict';
    const {estadisticas: ruta, hoy} = document.currentScript.dataset;
    const singular = {KG:'kilo', CAPACHO:'capacho', CAJA:'caja', BIN:'bin individual', BIN_GRUPO:'bin de cuadrilla'};
    const unidades = {KG:'Kilos', CAPACHO:'Capachos', CAJA:'Cajas', BIN:'Bines individuales', BIN_GRUPO:'Bines de cuadrilla'};
    const meses = ['Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre'];
    const iso = d => d.toISOString().slice(0,10);
    const fecha = s => new Date(s + 'T12:00:00Z');
    const mover = (s,n) => iso(new Date(+fecha(s) + 86400000*n));
    const primero = s => s.slice(0,7) + '-01';
    function desplazar(s,n) {
        const d = fecha(primero(s));
        d.setUTCMonth(d.getUTCMonth()+n);
        return iso(d);
    }
    const mes = s => meses[fecha(s).getUTCMonth()] + ' ' + s.slice(0,4);
    const corto = s => Number(s.slice(8)) + ' ' + mes(s).slice(0,3).toLowerCase();
    const largo = s => corto(s) + ' ' + s.slice(0,4);
    function dias(a,b) {
        const lista = [];
        for (let d=a; d<=b; d=mover(d,1)) lista.push(d);
        return lista;
    }
    function nodo(tipo, clase='', texto) {
        const n = document.createElement(tipo);
        n.className = clase;
        if (texto !== undefined) n.textContent = texto;
        return n;
    }
    function boton(texto, accion, activo, clase='') {
        const b = nodo('button', clase, texto);
        b.type = 'button';
        b.onclick = accion;
        if (activo !== undefined) b.setAttribute('aria-pressed', activo);
        return b;
    }
    function fila(padre, nombre, valor) {
        const f = nodo('div','est-fila');
        f.append(nodo('span','',nombre), nodo('strong','',valor));
        padre.append(f);
    }
    function dinero(n) {
        if (n == null) return 'Por confirmar';
        const [pesos, fraccion=''] = String(n).split('.');
        const decimales = fraccion.replace(/0+$/, '');
        return '$' + BigInt(pesos).toLocaleString('es-CL') + (decimales ? ','+decimales : '');
    }
    const svgNS = 'http://www.w3.org/2000/svg';
    function forma(padre, tipo, atributos) {
        const f = document.createElementNS(svgNS,tipo);
        for (const [k,v] of Object.entries(atributos)) f.setAttribute(k,v);
        padre.append(f);
        return f;
    }
    // Un factor común permite sumar cantidades decimales sin redondear las barras.
    function escala(filas) {
        const precision = filas.reduce((p,f)=>Math.max(p,(String(f.cantidad).split('.')[1] || '').length),0);
        const factor = 10n ** BigInt(precision);
        for (const f of filas) {
            const [entera, decimal=''] = String(f.cantidad).split('.');
            f.valor = BigInt(entera)*factor + BigInt(decimal.padEnd(precision,'0'));
        }
        return valor => (valor/factor).toLocaleString('es-CL') +
            (valor%factor ? ',' + String(valor%factor).padStart(precision,'0').replace(/0+$/,'') : '');
    }
    const suma = filas => filas.reduce((n,f)=>n+f.valor,0n);
    function grupos(filas) {
        const mapa = new Map();
        for (const f of filas) {
            if (!mapa.has(f.clave)) mapa.set(f.clave,{nombre:f.nombre, filas:[], valor:0n});
            const g = mapa.get(f.clave);
            g.filas.push(f);
            g.valor += f.valor;
        }
        return [...mapa.values()].sort((a,b)=>Number(b.valor-a.valor));
    }

    document.querySelectorAll('.modal[data-serie]').forEach(modal => {
        const nivel = modal.dataset.serie;
        const general = nivel==='general', personal = nivel==='personal';
        const caja = modal.querySelector('.modal-content');
        const cabecera = caja.querySelector('.modal-header');
        const originales = [...caja.children].filter(x => x!==cabecera);
        const panel = nodo('section','modal-body est-panel');
        const tabs = nodo('div','est-tabs');
        let clave, peticion, periodo, fin, inicio, unidad, asistencia, respuesta, elegida;
        let calendario, volver, evolucion;
        function cancelar() {
            peticion?.abort();
            calendario = null;
        }
        function activar(i) {
            cancelar();
            asistencia = i===2;
            originales.forEach(x => {
                x.hidden = i !== 0;
                x.inert = i !== 0;
            });
            const titulo = cabecera.querySelector('[data-accion-cuartel]');
            if (titulo) titulo.textContent = i ? 'Producción del cuartel' : 'Editar cuartel';
            panel.hidden = !i;
            [...tabs.children].forEach((b,j)=>b.setAttribute('aria-pressed',j===i));
            if (i) {
                periodo = asistencia ? 'asistencia' : '7';
                fin = hoy; inicio = mover(hoy,-6); unidad = null; evolucion = false;
                cargar();
            } else panel.replaceChildren();
        }
        modal.addEventListener('show.bs.modal', e => {
            if (!panel.isConnected) {
                modal.querySelector('.modal-dialog').classList.add('modal-lg','modal-fullscreen-md-down');
                if (!general) {
                    const textos = personal ? ['Datos','Producción','Asistencia'] : ['Detalles','Estadísticas'];
                    textos.forEach((t,i)=>tabs.append(boton(t,()=>activar(i),i===0)));
                    tabs.setAttribute('role','group');
                    tabs.setAttribute('aria-label','Secciones');
                    cabecera.after(tabs);
                }
                caja.append(panel);
            }
            clave = e.relatedTarget?.dataset.persona || modal.dataset.clave || '';
            activar(general ? 1 : 0);
        });
        modal.addEventListener('hide.bs.modal', cancelar);
        modal.addEventListener('hidden.bs.modal',()=>{panel.replaceChildren(); respuesta=null;});
        modal.addEventListener('keydown', e=>{
            if (e.key==='Escape' && calendario) {
                e.preventDefault(); e.stopImmediatePropagation(); cerrarCalendario();
            }
        },true);

        async function cargar() {
            cancelar();
            const turno = peticion = new AbortController();
            const params = new URLSearchParams({nivel,id:clave,periodo,fin});
            if (periodo==='rango') params.set('inicio',inicio);
            const estado = nodo('p','est-nota en-proceso','Consultando producción…');
            if (asistencia) estado.textContent = 'Consultando asistencia…';
            estado.setAttribute('role','status');
            panel.setAttribute('aria-busy','true');
            estado.setAttribute('role','status');
            const foco = modal.classList.contains('show') && !tabs.contains(document.activeElement);
            if (foco) modal.focus({preventScroll:true});
            panel.replaceChildren();
            controles();
            panel.append(estado);
            panel.scrollTop = 0;
            try {
                const r = await fetch(ruta+'?'+params,{cache:'no-store',signal:turno.signal});
                if (!r.ok || r.redirected) throw Error();
                const datos = await r.json();
                if (turno.signal.aborted) return;
                respuesta = datos;
                inicio = datos.inicio; fin = datos.fin; elegida = fin;
                panel.replaceChildren();
                controles();
                if (asistencia) mostrarMarcas();
                else produccion();
                if (modal.classList.contains('show') && !tabs.contains(document.activeElement)
                    && (foco || document.activeElement === document.body)) volver.focus({preventScroll:true});
            } catch (error) {
                if (turno.signal.aborted) return;
                estado.classList.remove('en-proceso');
                estado.textContent = 'No se pudieron consultar los datos.';
                panel.replaceChildren(estado, boton('Reintentar',cargar));
                modal.focus({preventScroll:true});
            } finally {
                if (peticion === turno) panel.removeAttribute('aria-busy');
            }
        }
        function controles() {
            const barra = nodo('div','est-barra');
            if (!asistencia) {
                for (const [p,t] of [['7','7 días'],['30','30 días'],['mes','Mes'],['rango','Rango']]) {
                    barra.append(boton(t,e=>{
                        if (p==='rango') return abrir(e.currentTarget,p);
                        periodo=p; cargar();
                    },periodo===p));
                }
            }
            const fechaVisible = asistencia || periodo==='mes' ? mes(fin) :
                periodo==='rango' ? largo(inicio)+' – '+largo(fin) : 'Hasta el '+largo(fin);
            volver = boton(fechaVisible,e=>abrir(e.currentTarget,periodo),undefined,'est-fecha');
            const icono=forma(volver,'svg',{viewBox:'0 0 24 24',width:18,height:18,'aria-hidden':true});
            forma(icono,'path',{d:'M3 5H21V21H3Z M7 2V8 M17 2V8 M3 11H21',fill:'none',stroke:'currentColor','stroke-width':2});
            volver.prepend(icono);
            if (asistencia) flechas(barra,volver,n=>{fin=desplazar(fin,n);cargar();},fin);
            else barra.append(volver);
            const ruta = document.getElementById('contenidoAplicacion')?.dataset.informes;
            if (ruta && !personal && (Date.parse(fin)-Date.parse(inicio))/86400000 < 31) {
                const filtros = new URLSearchParams({desde:inicio,hasta:fin});
                if (!general) filtros.set(nivel,clave);
                const enlace = nodo('a','btn btn-outline-success agro-boton','Reportes');
                enlace.href = ruta+'?'+filtros;
                barra.append(enlace);
            }
            panel.append(barra);
            if (!asistencia) panel.append(nodo('p','est-nota',largo(inicio)+' – '+largo(fin)+
                (modal.dataset.estado ? ' · '+modal.dataset.estado : '')));
        }
        function flechas(padre,centro,accion,base,anual=false) {
            for (const n of [-1,1]) {
                const b=boton(n<0?'‹':'›',()=>accion(n),undefined,'est-flecha');
                b.setAttribute('aria-label',(anual?'Año':'Mes')+(n<0?' anterior':' siguiente'));
                b.disabled = n>0 ? base.slice(0,anual?4:7)>=hoy.slice(0,anual?4:7) : base<'0003-01-01';
                if (n>0) padre.append(centro);
                padre.append(b);
            }
        }
        function cerrarCalendario() {
            calendario.remove(); calendario=null;
            [...panel.children].forEach(x=>x.hidden=false);
            volver.focus();
        }
        function abrir(origen,p) {
            if (panel.querySelector('[role=status]')) {
                cancelar();
                panel.querySelector('[role=status]').replaceWith(boton('Actualizar',cargar));
            }
            volver=origen;
            [...panel.children].forEach(x=>x.hidden=true);
            calendario=nodo('div','est-cal');
            panel.append(calendario);
            const anual = p==='mes' || p==='asistencia';
            let base=primero(fin), desde;
            function elegir(f) {
                if (p==='rango') {
                    if (!desde) { desde=f; pintar(); return; }
                    const [a,b]=[desde,f].sort();
                    if ((fecha(b)-fecha(a))/86400000>=366) {
                        calendario.querySelector('[role=status]').textContent='Máximo 366 días. Elige otro final.';
                        return;
                    }
                    inicio=a;fin=b;
                } else fin=f;
                periodo=p; cargar();
            }
            function pintar() {
                const nav=nodo('div','est-barra');
                flechas(nav,nodo('strong','',anual?base.slice(0,4):mes(base)),n=>{
                    base=desplazar(base,anual?12*n:n); pintar();
                },base,anual);
                const aviso=nodo('p','est-nota',p==='rango' ? (desde?'Desde '+largo(desde)+' · Elige el final':'Elige el inicio') : anual?'Elige el mes':'Elige la fecha final');
                aviso.setAttribute('role','status');
                const grid=nodo('div',anual?'est-meses':'est-semana');
                calendario.replaceChildren(nav,aviso,grid);
                if (anual) {
                    meses.forEach((m,i)=>{
                        const f=base.slice(0,5)+String(i+1).padStart(2,'0')+'-01';
                        const b=boton(m,()=>elegir(f),f===primero(fin));
                        b.disabled=f>hoy;grid.append(b);
                    });
                } else {
                    cabeceraSemana(grid,base);
                    for (const d of dias(base,mover(desplazar(base,1),-1))) {
                        const b=boton(Number(d.slice(8)),()=>elegir(d),d===(desde||fin));
                        b.disabled=d>hoy; b.setAttribute('aria-label',largo(d));grid.append(b);
                    }
                }
                const pie=nodo('div','est-barra');
                pie.append(boton('Hoy',()=>elegir(hoy)),boton('Cancelar',cerrarCalendario));
                calendario.append(pie);
                (grid.querySelector('[aria-pressed=true]') || nav.firstChild).focus();
            }
            pintar();
        }
        function cabeceraSemana(grid,base) {
            for (const d of ['Lu','Ma','Mi','Ju','Vi','Sá','Do']) grid.append(nodo('span','',d));
            for(let i=0;i<(fecha(base).getUTCDay()+6)%7;i++) grid.append(nodo('span'));
        }
        function mostrarMarcas() {
            const grid=nodo('div','est-semana'), detalle=nodo('div','est-detalle');
            cabeceraSemana(grid,inicio);
            const etiquetas={P:'Presente',A:'Ausente','':'Pendiente','!':'Discrepancia','–':'Sin registro'};
            const simbolos = {P:'✓', A:'×', '':'…', '!':'!', '–':'–'};
            const totales = {P:0,A:0,'':0,'!':0,'–':0};
            const resumen=nodo('div','est-estados');
            for (const d of dias(inicio,fin)) {
                const marcas=respuesta.marcas.filter(m=>m.fecha===d);
                const estados=new Set(marcas.map(m=>m.estado));
                const estado=estados.size>1?'!':marcas.length?marcas[0].estado:'–';
                totales[estado]++;
                function ver() {
                    grid.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed',false);
                    b.setAttribute('aria-pressed',true);
                    detalle.replaceChildren(nodo('h3','h6',largo(d)+' · '+etiquetas[estado]));
                    for (const m of marcas) fila(detalle,m.grupo,etiquetas[m.estado]);
                }
                const b=boton(Number(d.slice(8)),ver,false);
                b.append(nodo('small','',simbolos[estado]));
                b.dataset.marca=estado;
                b.setAttribute('aria-label',largo(d)+' · '+etiquetas[estado]);
                grid.append(b);
                if (d===fin) ver();
            }
            for (const [e,n] of Object.entries(totales)) {
                const item=indicador(etiquetas[e],n);
                item.dataset.marca=e;
                item.prepend(nodo('span','',simbolos[e]));
                resumen.append(item);
            }
            panel.append(resumen,grid,detalle);
        }
        function indicador(texto,n) {
            const el=nodo('div','',texto);
            el.append(nodo('strong','',n));
            return el;
        }
        function incompleto(d) {
            const faltan = respuesta.incompletas_por_dia[d] || [];
            return faltan.includes(unidad) || (unidad!=='BIN_GRUPO' && faltan.includes('*'));
        }
        function resumenPersonal(detalle,d) {
            const pago=respuesta.ganancias[d];
            if (!pago) return;
            const bloque=nodo('div','est-pago');
            const importes=[pago.confirmada,pago.provisional].filter(n=>n!=null).map(cantidad=>({cantidad}));
            const formato=escala(importes);
            fila(bloque,pago.parcial?'Ganancias conocidas del día':'Ganancias del día',
                importes.length?'$'+formato(suma(importes)):'Por confirmar');
            if (pago.confirmada!=null) fila(bloque,'Confirmadas',dinero(pago.confirmada));
            if (pago.provisional!=null) fila(bloque,'Provisionales',dinero(pago.provisional));
            if (pago.parcial) bloque.append(nodo('p','est-nota','Faltan datos para calcular el total.'));
            detalle.append(bloque);
        }
        function produccion() {
            const {filas,incompletas}=respuesta;
            if (incompletas) panel.append(nodo('p','est-nota',incompletas+(incompletas===1?' entrega':' entregas')+' sin unidad o cantidad válida. Totales parciales.'));
            if (nivel==='huerto'||nivel==='cuartel') panel.append(nodo('p','est-nota','Los bines de cuadrilla carecen de ubicación histórica y se consultan en el resumen general.'));
            if (!filas.length) {
                panel.append(nodo('p','est-detalle',incompletas?'Sin cantidades comprobables.':'Sin entregas registradas en este periodo.'));
                return;
            }
            const tipos=[...new Set(filas.map(f=>f.unidad))].sort();
            if (!tipos.includes(unidad)) unidad=tipos[0];
            const barra=nodo('div','est-barra'), cuerpo=nodo('div');
            panel.append(barra,cuerpo);
            for (const u of tipos) barra.append(boton(unidades[u],()=>{unidad=u; dibujar();},u===unidad));
            function dibujar() {
                [...barra.children].forEach((b,i)=>b.setAttribute('aria-pressed',tipos[i]===unidad));
                const datos=filas.filter(f=>f.unidad===unidad);
                const numero=escala(datos);
                const serie=dias(inicio,fin);
                const porDia=new Map(serie.map(d=>[d,[]]));
                datos.forEach(f=>porDia.get(f.fecha).push(f));
                const valores=serie.map(d=>suma(porDia.get(d)));
                const total=suma(datos);
                const max=valores.reduce((a,b)=>a>b?a:b,0n);
                const resumen=nodo('div','est-resumen');
                resumen.append(indicador('Total',numero(total)),indicador('Días con entregas',valores.filter(Boolean).length),
                    indicador('Máximo diario',numero(max)));
                const grafico=nodo('div','est-grafico'), detalle=nodo('div','est-detalle');
                detalle.setAttribute('aria-live','polite');
                cuerpo.replaceChildren(resumen,grafico,detalle);
                function verDia(d) {
                    elegida=d;
                    const registros=porDia.get(d);
                    const parcial=incompleto(d);
                    const cantidad=numero(suma(registros));
                    const medida=cantidad==='1'?singular[unidad]:unidades[unidad].toLowerCase();
                    const valor=parcial&&!registros.length?'Sin información fiable':
                        cantidad+' '+medida+(parcial?' (parcial)':'');
                    detalle.replaceChildren(nodo('h3','h6',largo(d)+' · '+valor));
                    if (!registros.length && !parcial) detalle.append(nodo('p','mb-0','Sin entregas registradas en esta unidad.'));
                    if (personal) resumenPersonal(detalle,d);
                    if (!personal) {
                        for (const g of grupos(registros)) fila(detalle,g.nombre,numero(g.valor));
                        return;
                    }
                    for (const modo of ['Individual','Colectivo','Sin modalidad']) {
                        const parte=registros.filter(f=>f.modo===modo);
                        if (!parte.length) continue;
                        detalle.append(nodo('h4','est-modo',modo+' · '+numero(suma(parte))));
                        for (const f of parte) {
                            fila(detalle,(f.hora||'Sin hora')+' · '+f.nombre+(f.grupo?' · '+f.grupo:''),
                                numero(f.valor)+(modo==='Colectivo'?'':' · '+dinero(f.monto)));
                        }
                        for (const f of parte.filter(f=>f.participacion)) {
                            fila(detalle,'Parte individual · '+f.grupo+' · '+(f.reparto==null?'Sin confirmar':f.cerrado?'Confirmada':'Provisional'),dinero(f.reparto));
                        }
                    }
                }
                if (general || personal) temporal(grafico,serie,porDia,numero,verDia);
                else distribucion(grafico,detalle,grupos(datos),total,numero,serie,porDia,verDia);
            }
            dibujar();
        }

        function temporal(contenedor,serie,porDia,numero,verDia) {
            const bloques=[];
            const limite=matchMedia('(max-width: 575px)').matches?7:10;
            const paso=Math.ceil(serie.length/limite);
            for(let i=0;i<serie.length;i+=paso) {
                const fechas=serie.slice(i,i+paso);
                const valor=fechas.reduce((a,d)=>a+suma(porDia.get(d)),0n);
                bloques.push({fechas,valor, parcial:fechas.some(incompleto)});
            }
            const max=bloques.reduce((m,b)=>b.valor>m?b.valor:m,1n);
            const lienzo=nodo('div','est-tiempo'), zona=nodo('div','est-bloque');
            const linea= !personal;
            const puntos=[];
            if (linea) lienzo.classList.add('est-linea');
            contenedor.append(lienzo,zona);
            for (const {fechas,valor,parcial} of bloques) {
                const altura=Number(valor*10000n/max)/100;
                const etiqueta=fechas.length===1?largo(fechas[0]):largo(fechas[0])+' – '+largo(fechas.at(-1));
                const leyenda=etiqueta+' · '+(parcial?(valor?numero(valor)+' conocidos':'Sin información fiable'):numero(valor));
                const seleccionar=()=>{
                    const actual=fechas.includes(elegida)?elegida:fechas.at(-1);
                    lienzo.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed',false);
                    b.setAttribute('aria-pressed',true);
                    if (paso>1) {
                        zona.replaceChildren(nodo('strong','',leyenda));
                        const diasBloque=nodo('div','est-barra');
                        for(const d of fechas) diasBloque.append(boton(corto(d),e=>{
                            diasBloque.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed',false);
                            e.currentTarget.setAttribute('aria-pressed',true);verDia(d);
                        },d===actual));
                        zona.append(diasBloque);
                    }
                    verDia(actual);
                };
                const b=boton('',seleccionar,false);
                b.onfocus=seleccionar;
                b.title=leyenda;
                b.setAttribute('aria-label',b.title);
                const pista=nodo('span','est-pista');
                pista.style.setProperty('--alto',altura+'%');
                const texto=parcial?(valor?numero(valor)+'*':'—'):numero(valor);
                const rotulo=nodo('b','est-valor',texto);
                if (parcial) pista.classList.add('est-incompleta');
                pista.append(rotulo);
                // El título accesible y el detalle mantienen las fechas completas.
                const dia = fecha => Number(fecha.slice(8));
                const intervalo = fechas.length === 1 ? corto(fechas[0]) : dia(fechas[0]) + '–' + dia(fechas.at(-1));
                const marca = nodo('span','est-fecha',intervalo);
                marca.dataset.dia = dia(fechas[0]);
                b.append(pista,marca);
                lienzo.append(b);
                puntos.push(!parcial?[(puntos.length+.5)*100/bloques.length,100-altura]:null);
                if (fechas.includes(elegida)) seleccionar();
            }
            // Bootstrap puede mostrar el modal después de recibir la serie.
            const rotulos=[...lienzo.querySelectorAll('.est-valor')];
            const ajustar=new ResizeObserver(([entrada])=>{
                if (!entrada.contentRect.width) return;
                const caben=rotulos.map(el=>el.offsetWidth+4<=el.parentElement.clientWidth);
                rotulos.forEach((el,i)=>el.style.visibility=caben[i]?'visible':'hidden');
            });
            ajustar.observe(lienzo);
            if (linea) {
                const svg=forma(lienzo,'svg',{viewBox:'0 0 100 100',preserveAspectRatio:'none','aria-hidden':true});
                // Interrumpir la curva cuando no hay entregas.
                puntos.forEach((p,i)=>{
                    if (!p || !puntos[i-1]) return;
                    const [x,y]=puntos[i-1], [a,b]=p, m=(x+a)/2;
                    const d='M'+x+' '+y+' C'+m+' '+y+' '+m+' '+b+' '+a+' '+b;
                    forma(svg,'path',{d:d+' V100 H'+x+' Z',fill:'currentColor',opacity:.13});
                    forma(svg,'path',{d,stroke:'currentColor',fill:'none','stroke-width':2,'vector-effect':'non-scaling-stroke'});
                });
            }
        }
        function distribucion(grafico,detalle,lista,total,numero,serie,porDia,verDia) {
            const huerto=nivel==='huerto';
            const navegacion=nodo('div','est-barra');
            const zona=nodo('div');
            grafico.append(navegacion,zona);
            function cambiar(diario) {
                evolucion = diario;
                [...navegacion.children].forEach((b,i)=>b.setAttribute('aria-pressed',Boolean(i)===diario));
                zona.replaceChildren();
                if (diario) return temporal(zona,serie,porDia,numero,verDia);
                zona.className=huerto?'est-distribucion':'';
                const leyenda=nodo('div','est-leyenda');
                const entradas=huerto&&lista.length>6 ?
                    [...lista.slice(0,5),{nombre:'Otros',valor:suma(lista.slice(5)),otros:lista.slice(5)}] : lista;
                const anillo=nodo('div','est-anillo');
                function aporte(n) {
                    if (!huerto || !total) return numero(n);
                    const decimas=(n*1000n+total/2n)/total;
                    return numero(n)+' · '+decimas/10n+','+decimas%10n+' %';
                }
                let svg, avance=0;
                if (huerto) {
                    zona.append(anillo);
                    svg=forma(anillo,'svg',{viewBox:'0 0 120 120','aria-hidden':true});
                    anillo.append(indicador(unidades[unidad],numero(total)));
                }
                zona.append(leyenda);
                function desglose(g) {
                    detalle.replaceChildren(nodo('h3','h6',g.nombre+' · '+numero(g.valor)));
                    if (g.otros) {
                        for(const otro of g.otros) detalle.append(boton(otro.nombre+' · '+aporte(otro.valor),()=>{
                            desglose(otro);
                            const volver=boton('Volver a Otros',()=>{desglose(g);detalle.querySelector('button').focus();});
                            detalle.prepend(volver);volver.focus();
                        }));
                        return;
                    }
                    const diarias=new Map();
                    for (const f of g.filas) diarias.set(f.fecha,(diarias.get(f.fecha)||0n)+f.valor);
                    for (const d of [...diarias.keys()].sort().reverse()) fila(detalle,largo(d),numero(diarias.get(d)));
                }
                entradas.forEach((g,i)=>{
                    const b=boton('',()=>{
                        leyenda.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed',false);
                        b.setAttribute('aria-pressed',true);desglose(g);
                    },i===0,'est-categoria');
                    b.append(nodo('span','',g.nombre),nodo('strong','',aporte(g.valor)));
                    if (huerto) {
                        const largoArco=Number(g.valor)/Number(total)*100;
                        const arco=forma(svg,'circle',{cx:60,cy:60,r:48,fill:'none',pathLength:100,
                            'stroke-width':15,'stroke-dasharray':largoArco+' 100','stroke-dashoffset':-avance});
                        avance+=largoArco;
                        arco.style.stroke='var(--serie-'+i+')';
                        arco.onclick=()=>{b.click();b.focus({preventScroll:true});};
                        b.style.setProperty('--marca','var(--serie-'+i+')');
                    } else {
                        const pista=nodo('span','est-horizontal');
                        pista.style.setProperty('--ancho',Number(g.valor)/Number(lista[0].valor)*100+'%');
                        b.append(pista);
                    }
                    leyenda.append(b);
                });
                desglose(entradas[0]);
            }
            navegacion.append(boton(huerto?'Por cuartel':'Por cuadrilla',()=>cambiar(false)),
                boton('Evolución diaria',()=>{zona.className=''; cambiar(true);}));
            cambiar(evolucion);
        }
    });
})();
