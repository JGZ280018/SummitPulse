const fs = require('fs');
const path = require('path');

const root = path.resolve(__dirname, '..');
const srcStatic = path.join(root, 'static');
const destWww = path.join(root, 'www');
const destStatic = path.join(destWww, 'static');

function copyDirSync(src, dest) {
  fs.mkdirSync(dest, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    const sPath = path.join(src, entry.name);
    const dPath = path.join(dest, entry.name);
    if (entry.isDirectory()) {
      copyDirSync(sPath, dPath);
    } else {
      fs.copyFileSync(sPath, dPath);
    }
  }
}

if (fs.existsSync(destWww)) {
  fs.rmSync(destWww, { recursive: true, force: true });
}
copyDirSync(srcStatic, destWww);
copyDirSync(srcStatic, destStatic);
console.log('Prepared Capacitor www bundle successfully.');
