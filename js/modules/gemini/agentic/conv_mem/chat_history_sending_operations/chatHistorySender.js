// Compatibility entry point; conv_mem.js initializes the shared sender before loading this script.
window.ConversationMemoryAgentic.sendChatHistory = window.ConversationMemoryAgentic.sendSavedHistoryContext;
window.sendChatHistory = window.ConversationMemoryAgentic.sendChatHistory;
