// Read-only in-memory directory fixture used by the import regressions.
class ImportFileHandle {
    constructor(name, text) {
        this.kind = 'file';
        this.name = name;
        this._text = text;
    }

    async getFile() {
        const text = this._text;
        return {
            async text() {
                return String(text);
            }
        };
    }
}

class ImportDirectoryHandle {
    constructor(name) {
        this.kind = 'directory';
        this.name = name;
        this.dirs = new Map();
        this.files = new Map();
    }

    addDirectory(name) {
        const dir = new ImportDirectoryHandle(name);
        this.dirs.set(name, dir);
        return dir;
    }

    addJsonFile(name, payload) {
        this.files.set(name, new ImportFileHandle(name, JSON.stringify(payload, null, 2)));
        return this;
    }

    async getDirectoryHandle(name) {
        if (!this.dirs.has(name)) throw new Error(`Missing dir: ${name}`);
        return this.dirs.get(name);
    }

    async getFileHandle(name) {
        if (!this.files.has(name)) throw new Error(`Missing file: ${name}`);
        return this.files.get(name);
    }

    async *entries() {
        for (const [name, handle] of this.dirs.entries()) yield [name, handle];
        for (const [name, handle] of this.files.entries()) yield [name, handle];
    }
}

module.exports = { ImportDirectoryHandle };
