// Pruebas locales sin navegador, red ni bases de datos.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const qrcode = require('../administracion/static/administracion/vendor/qrcode.js');
const jsQR = require('../administracion/static/administracion/vendor/jsQR.js');
const uuid = require('node:crypto').randomUUID();
const codigo = qrcode(0, 'M');
codigo.addData(uuid, 'Byte');
codigo.make();
const escala = 6, margen = 4, modulos = codigo.getModuleCount();
const ancho = (modulos + margen * 2) * escala;
const pixeles = new Uint8ClampedArray(ancho * ancho * 4);
for (let y = 0; y < ancho; y++) for (let x = 0; x < ancho; x++) {
    const fila = Math.floor(y / escala) - margen, columna = Math.floor(x / escala) - margen;
    const oscuro = fila >= 0 && columna >= 0 && fila < modulos && columna < modulos && codigo.isDark(fila, columna);
    const posicion = (y * ancho + x) * 4;
    pixeles[posicion] = pixeles[posicion + 1] = pixeles[posicion + 2] = oscuro ? 0 : 255;
    pixeles[posicion + 3] = 255;
}
assert.strictEqual(jsQR(pixeles, ancho, ancho).data, uuid);


// La lista de arranque del worker debe existir en un clon limpio.
const raiz = path.join(__dirname, '../administracion/static/administracion');
const worker = fs.readFileSync(path.join(raiz, 'pwa/service-worker.js'), 'utf8');
const lista = worker.match(/const recursos = \[([\s\S]+?)\]\.map/);
assert.ok(lista);
const archivos = Array.from(lista[1].matchAll(/'([^']+)'/g), grupo => grupo[1]);
assert.ok(archivos.includes('js/jornada_offline.js'));
for (const archivo of archivos) assert.ok(fs.statSync(path.join(raiz, archivo)).isFile(), archivo);
console.log('QR verificado y %d recursos del service worker disponibles.', archivos.length);
