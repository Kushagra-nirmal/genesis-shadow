import React, { useState, useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import {
  Send,
  Plus,
  Bot,
  User,
  Shield,
  Cpu,
  Globe,
  CheckCircle2,
  AlertTriangle,
  BookmarkPlus,
} from 'lucide-react';
import { Header } from '../components/layout/Header';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { chatService } from '../services/chatService';
import { memoryService } from '../services/memoryService';
import { useSettings } from '../context/SettingsContext';
import { useAuth } from '../context/AuthContext';
import type { Conversation, ChatMessage, LLMStatus } from '../types';

export const ChatPage: React.FC = () => {
  const { isUnlocked } = useAuth();
  const { language, setLanguage } = useSettings();

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConv, setActiveConv] = useState<Conversation | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputMessage, setInputMessage] = useState('');
  const [llmStatus, setLlmStatus] = useState<LLMStatus | null>(null);
  const [storeConversationHistory, setStoreConversationHistory] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [stagingMessageId, setStagingMessageId] = useState<string | number | null>(null);
  const [stagedMessageIds, setStagedMessageIds] = useState<Set<string | number>>(() => new Set());

  const messagesEndRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    if (!isUnlocked) return;
    loadConversations();
    checkLlm();
  }, [isUnlocked]);

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  const checkLlm = async () => {
    try {
      const status = await chatService.getLlmStatus();
      setLlmStatus(status);
    } catch {
      setLlmStatus(null);
    }
  };

  const loadConversations = async () => {
    setIsLoading(true);
    try {
      const list = await chatService.listConversations();
      setConversations(list);
      if (list.length > 0 && !activeConv) {
        selectConversation(list[0]);
      }
      setErrorMessage(null);
    } catch (err: any) {
      setErrorMessage(err.message || 'Failed to load conversations');
    } finally {
      setIsLoading(false);
    }
  };

  const selectConversation = async (convOrId: Conversation | string | number) => {
    try {
      if (typeof convOrId === 'object' && convOrId !== null) {
        setActiveConv(convOrId);
        const msgs = convOrId.messages && convOrId.messages.length > 0
          ? convOrId.messages
          : await chatService.getMessages(convOrId.id);
        setMessages(msgs);
        setStoreConversationHistory(convOrId.opt_in_context ?? convOrId.store_messages ?? false);
        setErrorMessage(null);
      } else {
        const conv = await chatService.getConversation(convOrId as string | number);
        setActiveConv(conv);
        setMessages(conv.messages || []);
        setStoreConversationHistory(conv.opt_in_context ?? conv.store_messages ?? false);
        setErrorMessage(null);
      }
    } catch (err: any) {
      setErrorMessage(err.message || 'Failed to select conversation');
    }
  };

  const handleCreateConversation = async () => {
    try {
      const newTitle = `Chat ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
      const created = await chatService.createConversation(newTitle, storeConversationHistory);
      setConversations([created, ...conversations]);
      setActiveConv(created);
      setMessages([]);
    } catch (err: any) {
      setErrorMessage(err.message || 'Failed to create new conversation');
    }
  };

  const handleSendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    const content = inputMessage.trim();
    if (!content || isSending) return;

    if (!activeConv) {
      // Auto-create conversation first
      try {
        const created = await chatService.createConversation('New Chat', storeConversationHistory);
        setConversations([created, ...conversations]);
        setActiveConv(created);
        await dispatchMessage(created.id, content);
      } catch (err: any) {
        setErrorMessage(err.message || 'Failed to start conversation');
      }
      return;
    }

    await dispatchMessage(activeConv.id, content);
  };

  const dispatchMessage = async (convId: string | number, content: string) => {
    setInputMessage('');
    setIsSending(true);
    setErrorMessage(null);

    // Optimistically show user message
    const tempUserMsg: ChatMessage = {
      id: Date.now(),
      conversation_id: convId,
      role: 'user',
      content,
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, tempUserMsg]);

    try {
      const assistantMsg = await chatService.sendMessage(convId, content, 'user');
      setMessages((prev) => [...prev, assistantMsg]);
    } catch (err: any) {
      setErrorMessage(`Ollama / Assistant response error: ${err.message || 'Inference failed'}`);
    } finally {
      setIsSending(false);
    }
  };

  const handleSaveAsMemoryCandidate = async (message: ChatMessage) => {
    if (stagingMessageId !== null || stagedMessageIds.has(message.id)) return;
    setStagingMessageId(message.id);
    setErrorMessage(null);
    try {
      await memoryService.suggestMemory({ content: message.content });
      setStagedMessageIds((previous) => new Set(previous).add(message.id));
    } catch (err: any) {
      setErrorMessage(err.message || 'Failed to stage memory candidate');
    } finally {
      setStagingMessageId(null);
    }
  };

  const getLanguagePromptHint = () => {
    switch (language) {
      case 'hi':
        return 'आप हिंदी में प्रश्न पूछ सकते हैं।';
      case 'hinglish':
        return 'Aap Hinglish mein baat kar sakte hain.';
      default:
        return 'Ask anything in English, Hindi, or Hinglish.';
    }
  };

  return (
    <div className="flex-1 flex flex-col h-full overflow-hidden">
      <Header
        title="AI Assistant Chat"
        subtitle="100% Local Inference via Ollama (127.0.0.1:11434)"
      />

      <div className="flex-1 flex overflow-hidden">
        {/* Conversations Sidebar */}
        <div className="w-72 bg-slate-950/60 border-r border-slate-800 flex flex-col justify-between shrink-0">
          <div className="p-4 border-b border-slate-800 flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">Conversations</h3>
            <button
              onClick={handleCreateConversation}
              className="p-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white transition text-xs flex items-center gap-1"
              title="New Conversation"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>New</span>
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-2 space-y-1">
            {isLoading ? (
              <LoadingSpinner size="sm" label="Loading..." />
            ) : conversations.length === 0 ? (
              <p className="text-xs text-slate-500 text-center py-6">No conversations yet</p>
            ) : (
              conversations.map((c) => (
                <button
                  key={c.id}
                  onClick={() => selectConversation(c)}
                  className={`w-full text-left px-3 py-2.5 rounded-xl text-xs font-medium transition duration-150 flex items-center justify-between ${
                    activeConv?.id === c.id
                      ? 'bg-indigo-950/70 border border-indigo-800/80 text-indigo-200'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900 border border-transparent'
                  }`}
                >
                  <span className="truncate">{c.title || `Chat ${c.id}`}</span>
                  {c.opt_in_context && (
                    <span className="text-[10px] text-indigo-400 font-mono bg-indigo-950 px-1.5 py-0.5 rounded border border-indigo-800">
                      History
                    </span>
                  )}
                </button>
              ))
            )}
          </div>

          {/* Local Model Status footer */}
          <div className="p-3 border-t border-slate-800 bg-slate-950 text-xs space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-slate-400 flex items-center gap-1.5">
                <Cpu className="w-3.5 h-3.5 text-indigo-400" />
                Local LLM
              </span>
              {llmStatus?.connected ? (
                <span className="text-emerald-400 text-[11px] font-mono flex items-center gap-1">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                  Online
                </span>
              ) : (
                <span className="text-amber-400 text-[11px] font-mono flex items-center gap-1">
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />
                  Fallback
                </span>
              )}
            </div>
            <div className="text-[11px] text-slate-500 font-mono truncate">
              {llmStatus?.model ? `Model: ${llmStatus.model}` : '127.0.0.1:11434'}
            </div>
          </div>
        </div>

        {/* Chat Main Area */}
        <div className="flex-1 flex flex-col bg-slate-900/30 overflow-hidden">
          {/* Conversation history setting and language switcher */}
          <div className="min-h-12 border-b border-slate-800 px-6 py-2 flex items-center justify-between gap-4 text-xs bg-slate-950/40">
            <div className="flex items-center gap-3">
              <label className="flex items-center gap-2 cursor-pointer text-slate-300">
                <input
                  type="checkbox"
                  checked={storeConversationHistory}
                  onChange={(e) => setStoreConversationHistory(e.target.checked)}
                  className="rounded bg-slate-800 border-slate-700 text-indigo-600 focus:ring-0 w-3.5 h-3.5 cursor-pointer"
                />
                <span className="font-medium">Store Conversation History</span>
              </label>
              <span className="text-slate-500 text-[11px]">
                For new conversations, saves turns only in that conversation. Cross-conversation memories are curated and approved in{' '}
                <Link to="/memory" className="text-indigo-300 hover:underline">Memory Center</Link>.
              </span>
            </div>

            <div className="flex items-center gap-2 text-slate-400">
              <Globe className="w-3.5 h-3.5 text-slate-400" />
              <span className="text-[11px] text-slate-400">{getLanguagePromptHint()}</span>
            </div>
          </div>

          {/* Messages Feed */}
          <div className="flex-1 overflow-y-auto p-6 space-y-4">
            {messages.length === 0 ? (
              <div className="h-full flex flex-col items-center justify-center text-center p-8 max-w-md mx-auto">
                <div className="p-4 bg-indigo-950/50 border border-indigo-800/60 rounded-2xl text-indigo-400 mb-3">
                  <Bot className="w-8 h-8" />
                </div>
                <h3 className="text-base font-semibold text-slate-200">Genesis Shadow AI Assistant</h3>
                <p className="mt-1 text-xs text-slate-400 leading-relaxed">
                  Local-first AI running entirely on your machine. No telemetry or prompt contents leave your local loopback interface.
                </p>
                <div className="mt-4 flex flex-wrap gap-2 justify-center">
                  <span className="px-2.5 py-1 rounded-lg bg-slate-800 text-[11px] text-slate-300">
                    English / हिंदी / Hinglish
                  </span>
                  <span className="px-2.5 py-1 rounded-lg bg-slate-800 text-[11px] text-slate-300">
                    Zero Cloud Inference
                  </span>
                </div>
              </div>
            ) : (
              messages.map((msg, idx) => (
                <div
                  key={idx}
                  className={`flex gap-3 max-w-3xl ${
                    msg.role === 'user' ? 'ml-auto justify-end' : 'mr-auto justify-start'
                  }`}
                >
                  {msg.role !== 'user' && (
                    <div className="w-8 h-8 rounded-xl bg-indigo-950 border border-indigo-800/80 text-indigo-400 flex items-center justify-center shrink-0">
                      <Bot className="w-4 h-4" />
                    </div>
                  )}

                  <div
                    className={`p-4 rounded-2xl text-sm leading-relaxed shadow-sm ${
                      msg.role === 'user'
                        ? 'bg-indigo-600 text-white rounded-tr-none'
                        : 'bg-slate-900 border border-slate-800 text-slate-200 rounded-tl-none'
                    }`}
                  >
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                    {msg.role === 'user' && (
                      <div className="mt-2 flex justify-end">
                        {stagedMessageIds.has(msg.id) ? (
                          <span className="text-[10px] text-emerald-200" role="status">
                            Candidate staged for review in{' '}
                            <Link to="/memory" className="underline">Memory Center</Link>
                          </span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => handleSaveAsMemoryCandidate(msg)}
                            disabled={stagingMessageId !== null}
                            className="inline-flex items-center gap-1 text-[10px] text-indigo-200 hover:text-white disabled:opacity-50"
                            aria-label={`Save as Memory Candidate: ${msg.content.slice(0, 60)}`}
                          >
                            <BookmarkPlus className="w-3 h-3" />
                            {stagingMessageId === msg.id ? 'Staging…' : 'Save as Memory Candidate'}
                          </button>
                        )}
                      </div>
                    )}
                    <span
                      className={`block mt-1 text-[10px] ${
                        msg.role === 'user' ? 'text-indigo-200 text-right' : 'text-slate-500'
                      }`}
                    >
                      {new Date(msg.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                    </span>
                  </div>

                  {msg.role === 'user' && (
                    <div className="w-8 h-8 rounded-xl bg-slate-800 border border-slate-700 text-slate-300 flex items-center justify-center shrink-0">
                      <User className="w-4 h-4" />
                    </div>
                  )}
                </div>
              ))
            )}

            {isSending && (
              <div className="flex gap-3 max-w-xl mr-auto">
                <div className="w-8 h-8 rounded-xl bg-indigo-950 border border-indigo-800/80 text-indigo-400 flex items-center justify-center shrink-0">
                  <Bot className="w-4 h-4" />
                </div>
                <div className="p-4 rounded-2xl bg-slate-900 border border-slate-800 text-slate-400 rounded-tl-none flex items-center gap-2 text-xs">
                  <span className="w-2 h-2 rounded-full bg-indigo-400 animate-ping" />
                  Generating response via local Ollama...
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          {/* Error Banner */}
          {errorMessage && (
            <div className="mx-6 mb-2 p-3 rounded-xl bg-rose-950/40 border border-rose-900 text-rose-300 text-xs flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 text-rose-400" />
              <span>{errorMessage}</span>
            </div>
          )}

          {/* Input Box */}
          <div className="p-4 border-t border-slate-800 bg-slate-950/80">
            <form onSubmit={handleSendMessage} className="flex gap-3 max-w-4xl mx-auto">
              <input
                type="text"
                value={inputMessage}
                onChange={(e) => setInputMessage(e.target.value)}
                placeholder="Type your message in English, Hindi, or Hinglish..."
                disabled={isSending}
                className="flex-1 px-4 py-3 bg-slate-900 border border-slate-700 rounded-xl text-slate-100 placeholder-slate-500 text-sm focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500 transition"
              />
              <button
                type="submit"
                disabled={!inputMessage.trim() || isSending}
                className="px-5 py-3 bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white rounded-xl font-medium transition flex items-center gap-2 text-sm shadow-md shadow-indigo-950"
              >
                <Send className="w-4 h-4" />
                <span>Send</span>
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
};
