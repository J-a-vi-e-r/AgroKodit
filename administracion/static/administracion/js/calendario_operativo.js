window.calendarioAgro = function(desde, hasta, hoy, actualizar) {
    const $ = selector => document.querySelector(selector);
    const dia = 86400000, tiempo = f => Date.parse(f + 'T00:00:00Z');
    const fecha = ms => new Date(ms).toISOString().slice(0, 10);
    const local = f => f.split('-').reverse().join('/');
    const abrir = $('#abrir-cal'), calendario = $('#calendario');
    let base, inicio;
    function cerrar() {
        calendario.hidden=true;
        abrir.setAttribute('aria-expanded','false');
        abrir.focus();
    }
    function pintar() {
        const actual = new Date(base+'T00:00:00Z');
        const titulo = actual.toLocaleDateString('es-CL',{month:'long',year:'numeric',timeZone:'UTC'});
        const mover = n => fecha(Date.UTC(actual.getUTCFullYear(),actual.getUTCMonth()+n,1));
        const boton = (nombre, fn) => {
            const b=document.createElement('button');
            b.type='button';
            b.textContent=nombre;
            b.onclick=fn;
            return b;
        };
        const nav=document.createElement('div');
        const anterior=boton('‹',()=>{base=mover(-1);pintar();});
        const siguiente=boton('›',()=>{base=mover(1);pintar();});
        anterior.setAttribute('aria-label','Mes anterior');
        siguiente.setAttribute('aria-label','Mes siguiente');
        siguiente.disabled=mover(1)>hoy;
        nav.append(anterior,titulo,siguiente);
        const texto=document.createElement('small');
        texto.setAttribute('role','status');
        texto.textContent=!hasta ? 'Elige el día de trabajo' : inicio?'Desde '+local(inicio)+' · Elige el final':'Elige el inicio del periodo';
        const grid=document.createElement('div');
        grid.className='est-semana';
        for (const d of ['Lu','Ma','Mi','Ju','Vi','Sá','Do']) {
            const s=document.createElement('span');
            s.textContent=d;
            grid.append(s);
        }
        for(let t=tiempo(base);t<tiempo(mover(1));t+=dia) {
            const valor=fecha(t);
            const b=boton(Number(valor.slice(8)),()=>{
                if (!hasta) { desde.value=valor; cerrar(); actualizar(); return; }
                if(!inicio) {inicio=valor; pintar(); return;}
                if(valor<inicio || t-tiempo(inicio)>=31*dia) {
                    texto.textContent='Elige un final desde '+local(inicio)+' y hasta 31 días incluidos.';
                    return;
                }
                desde.value=inicio;
                hasta.value=valor;
                cerrar();
                actualizar();
            });
            if(valor===base) b.style.gridColumnStart=String((actual.getUTCDay()+6)%7+1);
            b.disabled=valor>hoy;
            b.setAttribute('aria-label',local(valor));
            b.setAttribute('aria-pressed',String(valor===(inicio||desde.value)));
            grid.append(b);
        }
        calendario.replaceChildren(nav,texto,grid,boton('Cancelar',cerrar));
        (grid.querySelector('[aria-pressed=true]:enabled') || anterior).focus();
    }
    abrir.onclick=()=>{
        if (!calendario.hidden) return cerrar();
        inicio=null;
        base=(desde.value && desde.value <= hoy && desde.value>='0100-01-01' ? desde.value : hoy).slice(0,8)+'01';
        calendario.hidden=false;
        abrir.setAttribute('aria-expanded','true');
        pintar();
    };
    calendario.onkeydown=e=>{if(e.key==='Escape'){e.preventDefault();cerrar();}};
};
