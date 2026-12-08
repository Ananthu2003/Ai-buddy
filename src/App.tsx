import { StatusBar } from 'expo-status-bar';
import * as Speech from 'expo-speech';
import {
  ExpoSpeechRecognitionModule,
  useSpeechRecognitionEvent,
} from 'expo-speech-recognition';
import React, { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  type ScrollViewInstance,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native';
import SettingsModal from './SettingsModal';
import {
  BackendStatus,
  ChatMessage,
  ConnectionSettings,
  fetchBackendStatus,
  fetchConversation,
  loadActiveConversationId,
  loadConnectionSettings,
  saveActiveConversationId,
  saveConnectionSettings,
  sendChat,
} from './services/jarvisApi';

const QUICK_ACTIONS = [
  { icon: '◷', label: 'Set a timer', prompt: 'Set a timer for 10 minutes' },
  { icon: '✦', label: 'Plan my day', prompt: 'Help me plan my day' },
  { icon: '⌖', label: 'Find a place', prompt: 'Find a place nearby' },
  { icon: '✉', label: 'Draft a message', prompt: 'Help me draft a message' },
];

export default function App() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState('');
  const [isListening, setIsListening] = useState(false);
  const [voiceError, setVoiceError] = useState('');
  const [sendError, setSendError] = useState('');
  const [isSending, setIsSending] = useState(false);
  const [settingsVisible, setSettingsVisible] = useState(false);
  const [settingsLoaded, setSettingsLoaded] = useState(false);
  const [connectionSettings, setConnectionSettings] = useState<ConnectionSettings>({
    apiUrl: '',
    accessToken: '',
  });
  const [backendStatus, setBackendStatus] = useState<BackendStatus | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [isLoadingConversation, setIsLoadingConversation] = useState(true);
  const scrollView = useRef<ScrollViewInstance>(null);
  const requestController = useRef<AbortController | null>(null);
  const retryRequest = useRef<{
    conversationId: string | null;
    turnId: string;
    message: string;
  } | null>(null);
  const turnCounter = useRef(0);

  useEffect(() => {
    let active = true;
    const initialize = async () => {
      try {
        const [settings, savedConversationId] = await Promise.all([
          loadConnectionSettings(),
          loadActiveConversationId(),
        ]);
        if (!active) return;
        setConnectionSettings(settings);
        setSettingsLoaded(true);
        setConversationId(savedConversationId);

        if (settings.apiUrl && settings.accessToken) {
          fetchBackendStatus(settings)
            .then((status) => {
              if (active) setBackendStatus(status);
            })
            .catch((cause: unknown) => {
              if (active) {
                setSendError(
                  cause instanceof Error
                    ? `Saved backend is not reachable: ${cause.message}`
                    : 'Saved backend is not reachable.',
                );
              }
            });
        }

        if (savedConversationId && settings.apiUrl && settings.accessToken) {
          const conversation = await fetchConversation(settings, savedConversationId);
          if (active) {
            setMessages(
              conversation.messages.map((message, index) => ({
                id: `${savedConversationId}-${index}`,
                role: message.role,
                text: message.content,
              })),
            );
          }
        }
      } catch (cause) {
        if (active) {
          setSendError(
            cause instanceof Error
              ? `Could not restore secure settings: ${cause.message}`
              : 'Could not restore secure settings.',
          );
        }
      } finally {
        if (active) {
          setSettingsLoaded(true);
          setIsLoadingConversation(false);
        }
      }
    };
    void initialize();
    return () => {
      active = false;
      requestController.current?.abort();
      Speech.stop();
    };
  }, []);

  useSpeechRecognitionEvent('start', () => {
    setIsListening(true);
    setVoiceError('');
  });
  useSpeechRecognitionEvent('end', () => setIsListening(false));
  useSpeechRecognitionEvent('result', (event) => {
    setDraft(event.results.map((result) => result.transcript).join(' '));
  });
  useSpeechRecognitionEvent('error', (event) => {
    setIsListening(false);
    setVoiceError(`Voice input error: ${event.message || event.error}`);
  });

  const sendMessage = async (
    text: string,
    previousRequest?: {
      conversationId: string | null;
      turnId: string;
      message: string;
    },
  ) => {
    if (isSending || requestController.current) return;
    const trimmed = text.trim();
    if (!trimmed) return;
    if (!settingsLoaded) {
      setSendError('JARVIS is still loading its secure connection settings.');
      return;
    }
    if (!connectionSettings.apiUrl || !connectionSettings.accessToken) {
      setSendError('Connect a secure AI backend in Settings before sending a message.');
      setSettingsVisible(true);
      return;
    }

    const request = previousRequest ?? {
      conversationId,
      turnId: `${Date.now().toString(36)}_${(++turnCounter.current).toString(36)}_${Math.random().toString(36).slice(2, 10)}`,
      message: trimmed,
    };
    const userMessage: ChatMessage = {
      id: `${request.turnId}-user`,
      role: 'user',
      text: request.message,
    };

    if (!previousRequest) {
      setMessages((current) => [...current, userMessage]);
    }
    setIsSending(true);
    setSendError('');
    setDraft('');
    retryRequest.current = request;

    const controller = new AbortController();
    requestController.current = controller;
    const timeout = setTimeout(() => controller.abort(), 30_000);
    try {
      const response = await sendChat(connectionSettings, request, controller.signal);
      await saveActiveConversationId(response.conversation_id);
      setConversationId(response.conversation_id);
      setMessages((current) => [
        ...current,
        {
          id: `${request.turnId}-assistant`,
          role: 'assistant',
          text: response.reply,
        },
      ]);
      retryRequest.current = null;
      setSendError('');
    } catch (cause) {
      setSendError(
        cause instanceof Error
          ? cause.message
          : 'JARVIS could not complete that request. Check the connection and retry.',
      );
    } finally {
      clearTimeout(timeout);
      requestController.current = null;
      setIsSending(false);
    }
  };

  const startNewConversation = () => {
    if (isSending) return;
    setConversationId(null);
    setMessages([]);
    setSendError('');
    retryRequest.current = null;
    void saveActiveConversationId(null).catch((cause: unknown) => {
      setSendError(
        cause instanceof Error
          ? `Could not update secure conversation settings: ${cause.message}`
          : 'Could not update secure conversation settings.',
      );
    });
  };

  const loadSavedConversation = async (id: string) => {
    const conversation = await fetchConversation(connectionSettings, id);
    await saveActiveConversationId(id);
    setConversationId(id);
    setMessages(
      conversation.messages.map((message, index) => ({
        id: `${id}-${index}`,
        role: message.role,
        text: message.content,
      })),
    );
    setSendError('');
    retryRequest.current = null;
  };

  const handleConversationDeleted = async (id: string) => {
    if (id !== conversationId) return;
    await saveActiveConversationId(null);
    setConversationId(null);
    setMessages([]);
    retryRequest.current = null;
  };

  const handleConnectionSaved = async (settings: ConnectionSettings) => {
    const saved = await saveConnectionSettings(settings.apiUrl, settings.accessToken);
    setConnectionSettings(saved);
    setSendError('');
  };

  const toggleVoiceInput = async () => {
    if (isListening) {
      ExpoSpeechRecognitionModule.stop();
      return;
    }

    setVoiceError('');
    try {
      const permissions = await ExpoSpeechRecognitionModule.requestPermissionsAsync();
      if (!permissions.granted) {
        setVoiceError('Microphone and speech-recognition permissions are required for voice input.');
        return;
      }

      ExpoSpeechRecognitionModule.start({
        lang: 'en-US',
        interimResults: true,
        requiresOnDeviceRecognition: true,
      });
    } catch (error) {
      setVoiceError(
        error instanceof Error
          ? `Could not start voice input: ${error.message}`
          : 'Could not start voice input.',
      );
    }
  };

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      <KeyboardAvoidingView
        style={styles.screen}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        keyboardVerticalOffset={Platform.OS === 'ios' ? 8 : 0}
      >
        <View style={styles.header}>
          <View style={styles.brand}>
            <View style={styles.brandMark}>
              <Text style={styles.brandMarkText}>J</Text>
            </View>
            <View>
              <Text style={styles.brandName}>JARVIS</Text>
              <View style={styles.statusRow}>
                <View
                  style={[
                    styles.statusDot,
                    backendStatus?.configured && styles.statusDotConnected,
                  ]}
                />
                <Text style={styles.statusText}>
                  {backendStatus?.configured ? 'AI BACKEND CONNECTED' : 'PERSONAL ASSISTANT'}
                </Text>
              </View>
            </View>
          </View>
          <View style={styles.headerActions}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Start a new conversation"
              disabled={isSending}
              onPress={startNewConversation}
              style={styles.infoButton}
            >
              <Text style={styles.infoButtonText}>＋</Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Open JARVIS settings"
              onPress={() => setSettingsVisible(true)}
              style={styles.infoButton}
            >
              <Text style={styles.infoButtonText}>⚙</Text>
            </Pressable>
          </View>
        </View>

        <ScrollView
          ref={scrollView}
          contentContainerStyle={styles.content}
          keyboardShouldPersistTaps="handled"
          onContentSizeChange={() => scrollView.current?.scrollToEnd({ animated: true })}
          showsVerticalScrollIndicator={false}
        >
          <View style={styles.greeting}>
            <Text style={styles.eyebrow}>YOUR DAY, IN GOOD HANDS</Text>
            <Text style={styles.title}>
              At your{'\n'}
              <Text style={styles.titleAccent}>service.</Text>
            </Text>
            <Text style={styles.subtitle}>
              A thoughtful assistant for the things that matter.
            </Text>
          </View>

          <Pressable
            accessibilityRole="button"
            onPress={() => setSettingsVisible(true)}
            style={styles.connectionCard}
          >
            <View style={styles.connectionIcon}>
              <Text style={styles.connectionIconText}>✦</Text>
            </View>
            <View style={styles.connectionCopy}>
              <Text style={styles.connectionTitle}>
                {backendStatus?.configured
                  ? `AI backend · ${backendStatus.model}`
                  : 'Connect your private AI backend'}
              </Text>
              <Text style={styles.connectionDescription}>
                {backendStatus?.configured
                  ? 'Chats use your configured server and provider'
                  : 'Provider keys stay on your server'}
              </Text>
            </View>
            <Text style={styles.chevron}>›</Text>
          </Pressable>

          <View style={styles.sectionHeading}>
            <Text style={styles.sectionTitle}>QUICK ACTIONS</Text>
            <Text style={styles.sectionHint}>Tap to get started</Text>
          </View>
          <View style={styles.actionsGrid}>
            {QUICK_ACTIONS.map((action) => (
              <Pressable
                accessibilityRole="button"
                key={action.label}
                onPress={() => sendMessage(action.prompt)}
                style={({ pressed }) => [
                  styles.actionCard,
                  pressed && styles.pressed,
                ]}
              >
                <Text style={styles.actionIcon}>{action.icon}</Text>
                <Text style={styles.actionLabel}>{action.label}</Text>
                <Text style={styles.actionArrow}>↗</Text>
              </Pressable>
            ))}
          </View>

          <View style={styles.sectionHeading}>
            <Text style={styles.sectionTitle}>YOUR JARVIS CONVERSATION</Text>
            <Text style={styles.sectionHint}>Server-backed · private memory is separate</Text>
          </View>
          <View style={styles.conversation}>
            {isLoadingConversation ? (
              <View style={styles.loadingRow}>
                <ActivityIndicator color="#8FE0E6" />
                <Text style={styles.sectionHint}>Restoring your conversation…</Text>
              </View>
            ) : messages.length === 0 ? (
              <View style={styles.emptyConversation}>
                <Text style={styles.emptyConversationTitle}>At your service.</Text>
                <Text style={styles.emptyConversationText}>
                  Connect your secure AI backend in Settings, then start a conversation.
                </Text>
              </View>
            ) : null}
            {messages.map((message) => (
              <View
                key={message.id}
                style={[
                  styles.messageRow,
                  message.role === 'user' && styles.userMessageRow,
                ]}
              >
                {message.role === 'assistant' && (
                  <View style={styles.avatar}>
                    <Text style={styles.avatarText}>J</Text>
                  </View>
                )}
                <View
                  style={[
                    styles.messageBubble,
                    message.role === 'user'
                      ? styles.userBubble
                      : styles.assistantBubble,
                  ]}
                >
                  <Text
                    style={[
                      styles.messageText,
                      message.role === 'user' && styles.userMessageText,
                    ]}
                  >
                    {message.text}
                  </Text>
                  {message.role === 'assistant' && (
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel="Read response aloud"
                      onPress={() => Speech.speak(message.text)}
                      style={styles.speakButton}
                    >
                      <Text style={styles.speakButtonText}>▶  Listen</Text>
                    </Pressable>
                  )}
                </View>
              </View>
            ))}
          </View>
        </ScrollView>

        <View style={styles.composerWrap}>
          {voiceError ? (
            <Text accessibilityRole="alert" style={styles.voiceError}>
              {voiceError}
            </Text>
          ) : isListening ? (
            <Text accessibilityLiveRegion="polite" style={styles.listeningLabel}>
              LISTENING · TAP THE MIC TO FINISH
            </Text>
          ) : null}
          {sendError ? (
            <View style={styles.errorRow}>
              <Text accessibilityRole="alert" style={styles.sendError}>
                {sendError}
              </Text>
              {retryRequest.current && !isSending && (
                <Pressable
                  accessibilityRole="button"
                  onPress={() => {
                    if (retryRequest.current) {
                      void sendMessage(retryRequest.current.message, retryRequest.current);
                    }
                  }}
                  style={styles.retryButton}
                >
                  <Text style={styles.retryButtonText}>Retry</Text>
                </Pressable>
              )}
            </View>
          ) : isSending ? (
            <View accessibilityLiveRegion="polite" style={styles.loadingRow}>
              <ActivityIndicator color="#8FE0E6" size="small" />
              <Text style={styles.listeningLabel}>JARVIS IS THINKING</Text>
            </View>
          ) : null}
          <View style={styles.composer}>
            <TextInput
              accessibilityLabel="Message JARVIS"
              onChangeText={setDraft}
              onSubmitEditing={() => sendMessage(draft)}
              placeholder="Ask me anything..."
              placeholderTextColor="#737E91"
              returnKeyType="send"
              style={styles.input}
              value={draft}
            />
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={isListening ? 'Stop voice input' : 'Start voice input'}
              accessibilityState={{ selected: isListening }}
              onPress={() => {
                Speech.stop();
                void toggleVoiceInput();
              }}
              style={({ pressed }) => [
                styles.micButton,
                isListening && styles.micButtonActive,
                pressed && styles.pressed,
              ]}
            >
              <Text style={[styles.micButtonText, isListening && styles.micButtonTextActive]}>
                {isListening ? '■' : '●'}
              </Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={isSending ? 'Stop response' : 'Send message'}
              disabled={!isSending && !draft.trim()}
              onPress={() => {
                if (isSending) {
                  requestController.current?.abort();
                  return;
                }
                void sendMessage(draft);
              }}
              style={({ pressed }) => [
                styles.sendButton,
                isSending && styles.stopButton,
                !isSending && !draft.trim() && styles.sendButtonDisabled,
                pressed && styles.pressed,
              ]}
            >
              <Text style={styles.sendButtonText}>{isSending ? '■' : '↑'}</Text>
            </Pressable>
          </View>
          <Text style={styles.footerNote}>
            {backendStatus?.configured
              ? 'MESSAGES USE YOUR BACKEND AND ITS AI PROVIDER'
              : 'AI BACKEND SETUP REQUIRED · NO LOCAL DEMO REPLIES'}
          </Text>
        </View>
      </KeyboardAvoidingView>
      <SettingsModal
        activeConversationId={conversationId}
        onBackendStatusChange={setBackendStatus}
        onClose={() => setSettingsVisible(false)}
        onConnectionSaved={handleConnectionSaved}
        onConversationDeleted={handleConversationDeleted}
        onConversationSelected={loadSavedConversation}
        settings={connectionSettings}
        visible={settingsVisible}
      />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#080D18',
  },
  screen: {
    flex: 1,
  },
  header: {
    height: 70,
    paddingHorizontal: 22,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    borderBottomWidth: 1,
    borderBottomColor: '#172132',
  },
  brand: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 11,
  },
  brandMark: {
    width: 38,
    height: 38,
    borderRadius: 13,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#14283A',
    borderWidth: 1,
    borderColor: '#24516A',
  },
  brandMarkText: {
    color: '#8EE6ED',
    fontSize: 20,
    fontWeight: '700',
  },
  brandName: {
    color: '#F3F6FB',
    fontSize: 13,
    fontWeight: '700',
    letterSpacing: 2.4,
  },
  statusRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    marginTop: 4,
  },
  statusDot: {
    width: 6,
    height: 6,
    borderRadius: 3,
    backgroundColor: '#D5A95E',
  },
  statusDotConnected: {
    backgroundColor: '#79D7C2',
  },
  statusText: {
    color: '#8390A4',
    fontSize: 8,
    letterSpacing: 1.15,
  },
  infoButton: {
    width: 34,
    height: 34,
    borderRadius: 17,
    borderWidth: 1,
    borderColor: '#263347',
    alignItems: 'center',
    justifyContent: 'center',
  },
  headerActions: {
    flexDirection: 'row',
    gap: 8,
  },
  infoButtonText: {
    color: '#AFBACB',
    fontSize: 14,
    fontWeight: '600',
  },
  content: {
    paddingHorizontal: 22,
    paddingBottom: 22,
  },
  greeting: {
    paddingTop: 29,
    paddingBottom: 24,
  },
  eyebrow: {
    color: '#80DCE3',
    fontSize: 9,
    fontWeight: '700',
    letterSpacing: 2,
  },
  title: {
    color: '#F4F6FA',
    fontSize: 40,
    lineHeight: 44,
    fontWeight: '500',
    letterSpacing: -1.6,
    marginTop: 12,
  },
  titleAccent: {
    color: '#91E0E5',
  },
  subtitle: {
    color: '#9AA6B8',
    fontSize: 13,
    marginTop: 10,
  },
  connectionCard: {
    backgroundColor: '#101B2A',
    borderWidth: 1,
    borderColor: '#1C2C40',
    borderRadius: 14,
    padding: 14,
    flexDirection: 'row',
    alignItems: 'center',
    marginBottom: 29,
  },
  connectionIcon: {
    width: 38,
    height: 38,
    borderRadius: 12,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#172A3C',
  },
  connectionIconText: {
    color: '#93DFE5',
    fontSize: 18,
  },
  connectionCopy: {
    flex: 1,
    marginLeft: 12,
  },
  connectionTitle: {
    color: '#E8EDF5',
    fontSize: 12,
    fontWeight: '600',
  },
  connectionDescription: {
    color: '#8591A4',
    fontSize: 10,
    marginTop: 4,
  },
  chevron: {
    color: '#8393A9',
    fontSize: 22,
    marginLeft: 8,
  },
  sectionHeading: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 12,
  },
  sectionTitle: {
    color: '#AAB5C6',
    fontSize: 9,
    fontWeight: '700',
    letterSpacing: 1.6,
  },
  sectionHint: {
    color: '#6E7A8E',
    fontSize: 10,
  },
  actionsGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 10,
    marginBottom: 28,
  },
  actionCard: {
    width: '48%',
    minHeight: 86,
    flexGrow: 1,
    backgroundColor: '#0E1725',
    borderWidth: 1,
    borderColor: '#1C293A',
    borderRadius: 13,
    padding: 13,
    justifyContent: 'space-between',
  },
  pressed: {
    opacity: 0.72,
  },
  actionIcon: {
    color: '#8FDDE4',
    fontSize: 17,
  },
  actionLabel: {
    color: '#DDE4EE',
    fontSize: 11,
    fontWeight: '500',
  },
  actionArrow: {
    position: 'absolute',
    right: 12,
    top: 12,
    color: '#58677D',
    fontSize: 13,
  },
  conversation: {
    gap: 14,
  },
  emptyConversation: {
    padding: 18,
    borderRadius: 15,
    borderWidth: 1,
    borderColor: '#1A293A',
    backgroundColor: '#101B29',
  },
  emptyConversationTitle: {
    color: '#E8F1F4',
    fontSize: 17,
    fontWeight: '600',
  },
  emptyConversationText: {
    color: '#9AA6B8',
    fontSize: 12,
    lineHeight: 18,
    marginTop: 7,
  },
  loadingRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 9,
    paddingVertical: 8,
  },
  messageRow: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 9,
  },
  userMessageRow: {
    justifyContent: 'flex-end',
  },
  avatar: {
    width: 27,
    height: 27,
    borderRadius: 10,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#14283A',
    borderWidth: 1,
    borderColor: '#24516A',
  },
  avatarText: {
    color: '#8EE6ED',
    fontWeight: '700',
    fontSize: 12,
  },
  messageBubble: {
    maxWidth: '84%',
    borderRadius: 15,
    paddingHorizontal: 13,
    paddingVertical: 11,
  },
  assistantBubble: {
    backgroundColor: '#111C2B',
    borderBottomLeftRadius: 5,
    borderWidth: 1,
    borderColor: '#1A293A',
  },
  userBubble: {
    backgroundColor: '#183143',
    borderBottomRightRadius: 5,
  },
  messageText: {
    color: '#D7DFEA',
    fontSize: 12,
    lineHeight: 19,
  },
  userMessageText: {
    color: '#E8F4F5',
  },
  speakButton: {
    alignSelf: 'flex-start',
    marginTop: 9,
    paddingTop: 7,
    borderTopWidth: 1,
    borderTopColor: '#253448',
  },
  speakButtonText: {
    color: '#89D8DF',
    fontSize: 10,
    fontWeight: '600',
  },
  composerWrap: {
    paddingHorizontal: 18,
    paddingTop: 10,
    paddingBottom: 7,
    backgroundColor: '#080D18',
    borderTopWidth: 1,
    borderTopColor: '#172132',
  },
  composer: {
    minHeight: 48,
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#111A28',
    borderWidth: 1,
    borderColor: '#243247',
    borderRadius: 15,
    paddingLeft: 14,
    paddingRight: 6,
  },
  micButton: {
    width: 36,
    height: 36,
    borderRadius: 12,
    alignItems: 'center',
    justifyContent: 'center',
    marginRight: 6,
    backgroundColor: '#1A2738',
  },
  micButtonActive: {
    backgroundColor: '#4C2936',
  },
  micButtonText: {
    color: '#A8B5C7',
    fontSize: 13,
  },
  micButtonTextActive: {
    color: '#FF9CA8',
  },
  input: {
    flex: 1,
    color: '#EDF2F8',
    fontSize: 13,
    paddingVertical: 10,
  },
  sendButton: {
    width: 36,
    height: 36,
    borderRadius: 12,
    backgroundColor: '#73CED5',
    alignItems: 'center',
    justifyContent: 'center',
  },
  sendButtonDisabled: {
    backgroundColor: '#273547',
  },
  stopButton: {
    backgroundColor: '#EC8291',
  },
  sendButtonText: {
    color: '#09121C',
    fontSize: 20,
    lineHeight: 24,
    fontWeight: '600',
  },
  footerNote: {
    color: '#667389',
    textAlign: 'center',
    fontSize: 8,
    letterSpacing: 1.1,
    marginTop: 9,
  },
  listeningLabel: {
    color: '#89D8DF',
    fontSize: 9,
    letterSpacing: 1.1,
    marginBottom: 8,
    marginLeft: 5,
  },
  voiceError: {
    color: '#FF9CA8',
    fontSize: 11,
    lineHeight: 16,
    marginBottom: 8,
    marginHorizontal: 5,
  },
  errorRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    marginHorizontal: 5,
    marginBottom: 8,
  },
  sendError: {
    flex: 1,
    color: '#FF9CAA',
    fontSize: 11,
    lineHeight: 16,
  },
  retryButton: {
    paddingHorizontal: 11,
    paddingVertical: 7,
    backgroundColor: '#1B2C40',
    borderRadius: 9,
  },
  retryButtonText: {
    color: '#94E0E5',
    fontSize: 10,
    fontWeight: '700',
  },
});
