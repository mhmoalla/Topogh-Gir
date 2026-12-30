// Build-time only. Windows Explorer and Tk share the same vector artwork.
const fs = require('node:fs');
const sharp = require('sharp');
process.chdir(__dirname);
async function build() {
  const sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256];
  const table = Buffer.alloc(6 + sizes.length * 16);
  table.writeUInt16LE(1, 2);
  table.writeUInt16LE(sizes.length, 4);
  let offset = table.length;
  const images = [];
  for (const [i, size] of sizes.entries()) {
    const png = await sharp('podcast.svg', {density: 288}).resize(size, size)
      .png({compressionLevel: 9}).toBuffer();
    const p = 6 + 16 * i;
    table[p] = table[p+1] = size % 256;
    table.writeUInt16LE(1, p+4);
    table.writeUInt16LE(32, p+6);
    table.writeUInt32LE(png.length, p+8);
    table.writeUInt32LE(offset, p+12);
    images.push(png);
    offset += png.length;
    if ([16,32,48,64,256].includes(size)) fs.writeFileSync('icon'+size+'.png', png);
  }
  fs.writeFileSync('podcast.ico', Buffer.concat([table,...images]));
}
build().catch(e=>{ console.error(e);process.exitCode=1; });
