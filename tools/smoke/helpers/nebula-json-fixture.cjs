const fs = require('fs');
const path = require('path');
const vm = require('vm');

const REPO_ROOT = path.resolve(__dirname, '..', '..', '..');
const LINK_MODULE_PATHS = [
    'js/modules/features/search-advanced/sa-nebula-json-link.shared.js',
    'js/modules/features/search-advanced/sa-nebula-json-link.runtime.js',
    'js/modules/features/search-advanced/sa-nebula-json-link.js'
].map((relativePath) => path.join(REPO_ROOT, relativePath));
const PATCH_MODULE_PATHS = [
    'js/modules/core/categories.shared.js',
    'js/modules/features/search-advanced/sa-nebula-json-patch.shared.js',
    'js/modules/features/search-advanced/sa-nebula-json-patch.validate.js',
    'js/modules/features/search-advanced/sa-nebula-json-patch.apply.js',
    'js/modules/features/search-advanced/sa-nebula-json-patch.transaction.js',
    'js/modules/features/search-advanced/sa-nebula-json-patch.js'
].map((relativePath) => path.join(REPO_ROOT, relativePath));

function createHelpers() {
    function findById(workspaces, id) {
        const targetId = String(id || '');
        for (const workspace of Array.isArray(workspaces) ? workspaces : []) {
            if (String(workspace?.id || '') === targetId) return workspace;
            const found = findById(workspace?.subTabs || [], targetId);
            if (found) return found;
        }
        return null;
    }

    function getPath(workspaces, id, currentPath = []) {
        const targetId = String(id || '');
        for (const workspace of Array.isArray(workspaces) ? workspaces : []) {
            const nextPath = currentPath.concat([workspace]);
            if (String(workspace?.id || '') === targetId) return nextPath;
            const found = getPath(workspace?.subTabs || [], targetId, nextPath);
            if (found.length) return found;
        }
        return [];
    }

    return { findById, getPath };
}

function loadModule(context, modulePath) {
    const source = fs.readFileSync(modulePath, 'utf8');
    vm.runInNewContext(source, context, { filename: modulePath });
}

function loadNebulaJsonModules(context) {
    LINK_MODULE_PATHS.concat(PATCH_MODULE_PATHS).forEach((modulePath) => loadModule(context, modulePath));
}

module.exports = { createHelpers, loadNebulaJsonModules };
