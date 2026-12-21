// Compatibility entry point; conv_mem.js initializes the shared sender before loading this script.
window.ConversationMemoryAgentic.sendLoadedHistoryAsContext = window.ConversationMemoryAgentic.sendSavedHistoryContext;
window.sendLoadedHistoryAsContext = window.ConversationMemoryAgentic.sendLoadedHistoryAsContext;
