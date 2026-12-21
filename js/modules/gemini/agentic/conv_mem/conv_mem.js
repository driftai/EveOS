// js/modules/gemini/agentic/Conversation_Memory_Agentic/Conversation_Memory_Agentic.js
// Loads and connects all conversation memory related functionality

console.log("js/modules/gemini/agentic/Conversation_Memory_Agentic/Conversation_Memory_Agentic.js started loading");

// Initialize the ConversationMemoryAgentic namespace
window.ConversationMemoryAgentic = window.ConversationMemoryAgentic || {};

// Both saved-history entry points use this owner, regardless of script arrival order.
window.ConversationMemoryAgentic.sendSavedHistoryContext = function sendSavedHistoryContext() {
    const content = document.getElementById('previousConversationContent');
    if (!content) {
        if (typeof displayMessage === 'function') {
            displayMessage("System Message: Cannot send context - saved chat history is not open", true);
        }
        return;
    }
    const messages = content.getElementsByClassName('chat-message');
    let historyText = "[SYSTEM: Providing loaded chat history as context]\n\n";

    Array.from(messages).forEach(message => {
        if (message.textContent && !message.className.includes('previous-chat-controls')) {
            // Get the message text content
            let messageText = message.textContent.trim();

            // Check what type of message it is based on the class
            if (message.classList.contains('previous-user-message')) {
                // Replace [User]: with USER:
                messageText = messageText.replace(/^\[User\]:\s*/, "USER: ");
            } else if (message.classList.contains('previous-gemini-message')) {
                // Replace [Gemini]: with GEMINI:
                messageText = messageText.replace(/^\[Gemini\]:\s*/, "GEMINI: ");
            } else if (message.classList.contains('previous-system-message')) {
                // Replace [System]: with SYSTEM:
                messageText = messageText.replace(/^\[System\]:\s*/, "SYSTEM: ");
                // Skip system messages if they're just status updates
                if (messageText.includes("Connection") ||
                    messageText.includes("initialized") ||
                    messageText.includes("Processing")) {
                    return;
                }
            }

            historyText += messageText + "\n";
        }
    });

    historyText += "\n[SYSTEM: End of loaded history context. Please acknowledge this history and continue the conversation.]";

    // Display a preview of what's being sent in the system log
    if (typeof displayMessage === 'function') {
        displayMessage("System Message: Sending loaded chat history as context", true);
    }

    // Create a custom payload with history metadata flag
    const payload = {
        realtime_input: {
            media_chunks: [{
                mime_type: "text/plain",
                data: historyText
            }]
        },
        is_system_context: true,
        is_history_metadata: true
    };

    // Send the payload directly
    if (typeof webSocket !== 'undefined' && webSocket && webSocket.readyState === WebSocket.OPEN) {
        try {
            webSocket.send(JSON.stringify(payload));
        } catch (error) {
            console.error("Error sending loaded chat history context:", error);
            if (typeof displayMessage === 'function') {
                displayMessage("System Message: Error sending loaded chat history context", true);
            }
            return;
        }

        // Display the message in the system log
        if (typeof displayMessage === 'function') {
            displayMessage(historyText, true);
            displayMessage("System Message: Loaded chat history sent as context", true);
        }
    } else {
        if (typeof displayMessage === 'function') {
            displayMessage("System Message: Cannot send context - WebSocket not connected", true);
        }
    }
};

// Define the base path for conversation memory modules
const CONVERSATION_MEMORY_BASE_PATH = (window.GEMINI_APP_ROOT || '') + 'js/modules/gemini/agentic/conv_mem';

// List of conversation memory related scripts to load
const conversationMemoryScripts = [
    // Core state management
    `${CONVERSATION_MEMORY_BASE_PATH}/chat_history_state/chatHistoryState.js?v=eddf7a3276ce`,
    `${CONVERSATION_MEMORY_BASE_PATH}/chat_history_management/historyStateResetter.js?v=5f3c8ac82a7b`,

    // Memory and context control
    `${CONVERSATION_MEMORY_BASE_PATH}/context_memory_toggle_handler/contextMemoryToggleHandler.js?v=fbe9b809e6db`,

    // History sending operations
    `${CONVERSATION_MEMORY_BASE_PATH}/chat_history_sending_operations/chatHistorySender.js?v=9aa933a623cf`,
    `${CONVERSATION_MEMORY_BASE_PATH}/loaded_history_context_sending/loadedHistoryContextSender.js?v=0003f4c15cd4`,
    `${CONVERSATION_MEMORY_BASE_PATH}/initial_context_sending/initialContextSender.js?v=65b8f2517ebb`,
    `${CONVERSATION_MEMORY_BASE_PATH}/current_chat_context_sending/currentChatContextSender.js?v=f3e1dc0324a7`
];

// Load all conversation memory related scripts
function loadConversationMemoryScripts() {
    const fragment = document.createDocumentFragment();
    conversationMemoryScripts.forEach(scriptPath => {
        const script = document.createElement('script');
        script.src = scriptPath;
        script.defer = true;
        fragment.appendChild(script);
    });
    document.head.appendChild(fragment);
}

// Initialize the conversation memory module
function initializeConversationMemoryModule() {
    // Initialize any required state or event listeners here
    console.log("Initializing Conversation Memory Agentic module...");

    // Set up initial state
    Object.assign(window.ConversationMemoryAgentic, {
        resetHistoryState: null,    // Will be defined by historyStateResetter.js
        sendChatHistory: null,      // Will be defined by chatHistorySender.js
        sendInitialContext: null,   // Will be defined by initialContextSender.js
        sendCurrentChatAsContext: null, // Will be defined by currentChatContextSender.js
        historyLoaded: false,       // Will be managed by chatHistoryState.js
        historyMessages: new Set(), // Will be managed by chatHistoryState.js
        historyMessageOrder: [],    // Will be managed by chatHistoryState.js
        contextMemoryEnabled: true, // Default value, will be managed by contextMemoryToggleHandler.js
        ...window.ConversationMemoryAgentic
    });

    // Set up event listener for WebSocket connection to send initial context
    window.addEventListener('websocketConnected', () => {
        console.log("WebSocket connected, checking if initial context needs to be sent");
        // Check if chat was restored and context memory is enabled
        const chatRestored = localStorage.getItem('chatRestored') === 'true';
        if (chatRestored && window.ConversationMemoryAgentic.isContextMemoryEnabled()) {
            console.log("Chat was restored and context memory is enabled, scheduling initial context send");
            window.ConversationMemoryAgentic.scheduleInitialContextSending(true);
        }
    });

    console.log("Conversation Memory Agentic module initialized");
}

// Establish defaults/listeners before loading implementations, without a timer that can
// later erase functions or history populated by those implementations.
initializeConversationMemoryModule();
loadConversationMemoryScripts();

console.log("js/modules/gemini/agentic/Conversation_Memory_Agentic/Conversation_Memory_Agentic.js finished loading and initial execution");
