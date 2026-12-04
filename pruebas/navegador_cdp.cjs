// Automatización local con Edge/CDP y Node incorporados; sin paquetes adicionales.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {spawn} = require('node:child_process');
const esperar = ms => new Promise(resolve => setTimeout(resolve, ms));

class CDP {
    constructor(ws) {
        this.ws = ws; this.id = 0; this.pendientes = new Map(); this.eventos = new Map();
        ws.onmessage = mensaje => {
            const dato = JSON.parse(mensaje.data);
            if (dato.id) {
                const pendiente = this.pendientes.get(dato.id);
                if (pendiente) {
                    this.pendientes.delete(dato.id);
                    dato.error ? pendiente.reject(new Error(JSON.stringify(dato.error))) : pendiente.resolve(dato.result);
                }
            } else (this.eventos.get(dato.method) || []).forEach(f => f(dato.params));
        };
    }
    enviar(method, params = {}) {
        const id = ++this.id;
        return new Promise((resolve, reject) => {
            this.pendientes.set(id, {resolve, reject}); this.ws.send(JSON.stringify({id, method, params}));
        });
    }
    on(nombre, funcion) { this.eventos.set(nombre, [...(this.eventos.get(nombre) || []), funcion]); }
    async evaluar(expression) {
        const dato = await this.enviar('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
        if (dato.exceptionDetails) throw new Error(JSON.stringify(dato.exceptionDetails));
        return dato.result.value;
    }
    async hasta(expression, plazo = 12000) {
        const limite = Date.now() + plazo;
        while (Date.now() < limite) {
            if (await this.evaluar(expression).catch(() => false)) return;
            await esperar(80);
        }
        throw new Error('No se cumplió: ' + expression);
    }
    async navegar(url) {
        if (!url.startsWith('http://127.0.0.1:8012/')) throw new Error('Solo servidor aislado');
        await this.enviar('Page.navigate', {url});
        await this.hasta(`location.href === ${JSON.stringify(url)} && document.readyState === 'complete'`);
    }
    async captura(archivo) {
        await this.enviar('Page.bringToFront');
        const {data} = await this.enviar('Page.captureScreenshot', {format: 'png', captureBeyondViewport: false});
        fs.writeFileSync(archivo, Buffer.from(data, 'base64'));
    }
}

async function iniciar() {
    const carpeta = fs.mkdtempSync(path.join(os.tmpdir(), 'agrokodit-interfaz-'));
    const proceso = spawn('C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe', [
        '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
        '--remote-debugging-port=0', '--user-data-dir=' + carpeta, 'about:blank'],
        {stdio: 'ignore', windowsHide: true});
    const activo = path.join(carpeta, 'DevToolsActivePort');
    for (let n = 0; n < 100 && !fs.existsSync(activo); n++) await esperar(100);
    if (!fs.existsSync(activo)) throw new Error('No arrancó el Edge aislado');
    const puerto = Number(fs.readFileSync(activo, 'utf8').split('\n')[0]);
    const paginas = await (await fetch(`http://127.0.0.1:${puerto}/json/list`)).json();
    const ws = new WebSocket(paginas.find(p => p.type === 'page').webSocketDebuggerUrl);
    await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
    const cdp = new CDP(ws);
    await cdp.enviar('Page.enable'); await cdp.enviar('Runtime.enable');
    await cdp.enviar('Page.bringToFront');
    await cdp.enviar('Emulation.setFocusEmulationEnabled', {enabled: true});
    return {cdp, carpeta, cerrar: async () => {
        await cdp.enviar('Browser.close').catch(() => {}); ws.close();
        // No borrar perfiles ajenos ni almacenamiento de usuario. Este perfil nuevo
        // desechable se conserva para inspección; nunca abre el perfil habitual.
    }};
}
module.exports = {iniciar, esperar};
