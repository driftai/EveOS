'use strict';

// Isolated in-memory storage for the API cache smoke contracts.
function createLocalStorage() {
    return {
        _store: {},
        getItem(key) {
            return Object.prototype.hasOwnProperty.call(this._store, key) ? this._store[key] : null;
        },
        setItem(key, value) {
            this._store[key] = String(value);
        },
        removeItem(key) {
            delete this._store[key];
        }
    };
}

function createStorageManager() {
    const storageBuckets = {};
    return {
        categoryContext: null,
        setCategoryContext(categoryName) {
            this.categoryContext = categoryName;
        },
        loadData(key, defaultValue, context = null) {
            const ctx = context || this.categoryContext || '__global__';
            const bucket = storageBuckets[ctx] || {};
            return Object.prototype.hasOwnProperty.call(bucket, key) ? bucket[key] : defaultValue;
        },
        saveData(key, value, context = null) {
            const ctx = context || this.categoryContext || '__global__';
            storageBuckets[ctx] = storageBuckets[ctx] || {};
            storageBuckets[ctx][key] = value;
            return true;
        },
        deleteData(key, context = null) {
            const ctx = context || this.categoryContext || '__global__';
            if (storageBuckets[ctx]) {
                delete storageBuckets[ctx][key];
            }
            return true;
        }
    };
}

module.exports = { createLocalStorage, createStorageManager };
