import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import {
  ConnectionSettings,
  fetchBackendStatus,
  fetchConversations,
  fetchMemories,
  saveMemory,
  deleteConversation,
  deleteMemory,
  StoredConversation,
  StoredMemory,
  BackendStatus,
} from './services/jarvisApi';

type SettingsTab = 'connection' | 'conversations' | 'memories';

type SettingsModalProps = {
  visible: boolean;
  settings: ConnectionSettings;
  activeConversationId: string | null;
  onClose: () => void;
  onConnectionSaved: (settings: ConnectionSettings) => Promise<void>;
  onBackendStatusChange: (status: BackendStatus) => void;
  onConversationSelected: (conversationId: string) => Promise<void>;
  onConversationDeleted: (conversationId: string) => Promise<void>;
};

function confirmAction(title: string, detail: string, onConfirm: () => void) {
  Alert.alert(title, detail, [
    { text: 'Cancel', style: 'cancel' },
    { text: 'Delete', style: 'destructive', onPress: onConfirm },
  ]);
}

export default function SettingsModal({
  visible,
  settings,
  activeConversationId,
  onClose,
  onConnectionSaved,
  onBackendStatusChange,
  onConversationSelected,
  onConversationDeleted,
}: SettingsModalProps) {
  const [tab, setTab] = useState<SettingsTab>('connection');
  const [apiUrl, setApiUrl] = useState('');
  const [accessToken, setAccessToken] = useState('');
  const [memories, setMemories] = useState<StoredMemory[]>([]);
  const [conversations, setConversations] = useState<StoredConversation[]>([]);
  const [memoryContent, setMemoryContent] = useState('');
  const [memoryCategory, setMemoryCategory] = useState('preference');
  const [editingMemoryId, setEditingMemoryId] = useState<string | undefined>();
  const [memoryConsent, setMemoryConsent] = useState(false);
  const [isSavingConnection, setIsSavingConnection] = useState(false);
  const [isLoadingItems, setIsLoadingItems] = useState(false);
  const [isSavingMemory, setIsSavingMemory] = useState(false);
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [backendStatus, setBackendStatus] = useState<BackendStatus | null>(null);

  useEffect(() => {
    if (!visible) return;
    setApiUrl(settings.apiUrl);
    setAccessToken(settings.accessToken);
    setError('');
    setNotice('');
    setBackendStatus(null);
  }, [settings, visible]);

  useEffect(() => {
    if (!visible || tab === 'connection') return;
    let active = true;
    setIsLoadingItems(true);
    setError('');
    const load = tab === 'memories'
      ? fetchMemories(settings).then((items) => {
          if (active) setMemories(items);
        })
      : fetchConversations(settings).then((items) => {
          if (active) setConversations(items);
        });
    load
      .catch((cause: unknown) => {
        if (active) {
          setError(cause instanceof Error ? cause.message : 'Could not load saved data.');
        }
      })
      .finally(() => {
        if (active) setIsLoadingItems(false);
      });
    return () => {
      active = false;
    };
  }, [settings, tab, visible]);

  const saveConnection = async () => {
    setError('');
    setNotice('');
    setIsSavingConnection(true);
    try {
      const next = { apiUrl: apiUrl.trim(), accessToken: accessToken.trim() };
      await onConnectionSaved(next);
      setNotice('Connection settings saved securely. Checking the backend…');
      try {
        const status = await fetchBackendStatus(next);
        setBackendStatus(status);
        onBackendStatusChange(status);
        setNotice(
          status.configured
            ? `Backend connected · ${status.model}`
            : 'Backend connected, but the AI provider is not configured on the server yet.',
        );
      } catch (cause) {
        setError(
          cause instanceof Error
            ? `Settings saved securely, but the backend check failed: ${cause.message}`
            : 'Settings saved securely, but the backend could not be reached.',
        );
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not connect to the backend.');
    } finally {
      setIsSavingConnection(false);
    }
  };

  const resetMemoryForm = () => {
    setMemoryContent('');
    setMemoryCategory('preference');
    setEditingMemoryId(undefined);
    setMemoryConsent(false);
  };

  const editMemory = (memory: StoredMemory) => {
    setMemoryContent(memory.content);
    setMemoryCategory(memory.category);
    setEditingMemoryId(memory.id);
    setMemoryConsent(false);
    setError('');
    setNotice('');
  };

  const submitMemory = async () => {
    if (!memoryConsent) {
      setError('Confirm that you explicitly want JARVIS to save this memory.');
      return;
    }
    setIsSavingMemory(true);
    setError('');
    setNotice('');
    try {
      await saveMemory(settings, {
        id: editingMemoryId,
        content: memoryContent,
        category: memoryCategory,
      });
      setMemories(await fetchMemories(settings));
      setNotice(editingMemoryId ? 'Memory updated.' : 'Memory saved.');
      resetMemoryForm();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save this memory.');
    } finally {
      setIsSavingMemory(false);
    }
  };

  const removeMemory = (memory: StoredMemory) => {
    confirmAction(
      'Delete this memory?',
      'This permanently removes the saved memory from the backend.',
      () => {
        setIsBusy(true);
        setError('');
        deleteMemory(settings, memory.id)
          .then(() => fetchMemories(settings))
          .then(setMemories)
          .then(() => {
            if (editingMemoryId === memory.id) resetMemoryForm();
            setNotice('Memory deleted.');
          })
          .catch((cause: unknown) => {
            setError(cause instanceof Error ? cause.message : 'Could not delete this memory.');
          })
          .finally(() => setIsBusy(false));
      },
    );
  };

  const selectConversation = async (id: string) => {
    setIsBusy(true);
    setError('');
    try {
      await onConversationSelected(id);
      onClose();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load this conversation.');
    } finally {
      setIsBusy(false);
    }
  };

  const removeConversation = (conversation: StoredConversation) => {
    confirmAction(
      'Delete this conversation?',
      'This permanently removes its messages from the backend.',
      () => {
        setIsBusy(true);
        setError('');
        deleteConversation(settings, conversation.id)
          .then(() => onConversationDeleted(conversation.id))
          .then(() => fetchConversations(settings))
          .then(setConversations)
          .then(() => setNotice('Conversation deleted.'))
          .catch((cause: unknown) => {
            setError(cause instanceof Error ? cause.message : 'Could not delete this conversation.');
          })
          .finally(() => setIsBusy(false));
      },
    );
  };

  return (
    <Modal
      animationType="slide"
      onRequestClose={onClose}
      transparent
      visible={visible}
    >
      <View style={styles.backdrop}>
        <View style={styles.sheet}>
          <View style={styles.sheetHeader}>
            <View>
              <Text style={styles.eyebrow}>PERSONALIZE YOUR ASSISTANT</Text>
              <Text style={styles.title}>JARVIS settings</Text>
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Close settings"
              onPress={onClose}
              style={styles.closeButton}
            >
              <Text style={styles.closeButtonText}>×</Text>
            </Pressable>
          </View>

          <View style={styles.tabs}>
            {([
              ['connection', 'Backend'],
              ['conversations', 'History'],
              ['memories', 'Memories'],
            ] as const).map(([id, label]) => (
              <Pressable
                accessibilityRole="button"
                key={id}
                onPress={() => {
                  setTab(id);
                  setError('');
                  setNotice('');
                }}
                style={[styles.tab, tab === id && styles.activeTab]}
              >
                <Text style={[styles.tabLabel, tab === id && styles.activeTabLabel]}>
                  {label}
                </Text>
              </Pressable>
            ))}
          </View>

          <ScrollView
            contentContainerStyle={styles.body}
            keyboardShouldPersistTaps="handled"
            showsVerticalScrollIndicator={false}
          >
            {tab === 'connection' && (
              <View>
                <Text style={styles.sectionTitle}>SECURE AI BACKEND</Text>
                <Text style={styles.description}>
                  Connect an HTTPS backend. The LLM provider key belongs on that server; it is
                  never stored in this app.
                </Text>
                <Text style={styles.fieldLabel}>Backend HTTPS URL</Text>
                <TextInput
                  autoCapitalize="none"
                  autoCorrect={false}
                  keyboardType="url"
                  onChangeText={setApiUrl}
                  placeholder="https://jarvis.example.com"
                  placeholderTextColor="#68778D"
                  style={styles.field}
                  value={apiUrl}
                />
                <Text style={styles.fieldLabel}>Backend access token</Text>
                <TextInput
                  autoCapitalize="none"
                  autoCorrect={false}
                  onChangeText={setAccessToken}
                  placeholder="At least 32 characters"
                  placeholderTextColor="#68778D"
                  secureTextEntry
                  style={styles.field}
                  value={accessToken}
                />
                <Pressable
                  accessibilityRole="button"
                  disabled={isSavingConnection}
                  onPress={saveConnection}
                  style={[styles.primaryButton, isSavingConnection && styles.disabledButton]}
                >
                  {isSavingConnection ? (
                    <ActivityIndicator color="#08131D" />
                  ) : (
                    <Text style={styles.primaryButtonText}>Save & test backend</Text>
                  )}
                </Pressable>
                {backendStatus && (
                  <Text style={styles.description}>
                    {backendStatus.configured
                      ? `AI is ready · ${backendStatus.model}`
                      : 'The backend is reachable; configure its LLM provider key before chatting.'}
                  </Text>
                )}
                <View style={styles.noticeCard}>
                  <Text style={styles.noticeTitle}>Your privacy</Text>
                  <Text style={styles.noticeText}>
                    Conversation messages are stored on your configured backend for up to 30 days.
                    The server sends conversation context to the LLM provider when you chat.
                    Credentials entered here are stored using Android Keystore or iOS Keychain.
                  </Text>
                </View>
              </View>
            )}

            {tab === 'conversations' && (
              <View>
                <Text style={styles.sectionTitle}>SAVED CONVERSATIONS</Text>
                <Text style={styles.description}>
                  Conversation history is separate from the memories you choose to save.
                </Text>
                {isLoadingItems && <ActivityIndicator color="#8FE0E6" />}
                {!isLoadingItems && conversations.length === 0 && (
                  <Text style={styles.emptyState}>No saved conversations yet.</Text>
                )}
                {conversations.map((conversation) => (
                  <View key={conversation.id} style={styles.listItem}>
                    <Pressable
                      accessibilityRole="button"
                      disabled={isBusy}
                      onPress={() => selectConversation(conversation.id)}
                      style={styles.listItemMain}
                    >
                      <Text style={styles.listItemTitle} numberOfLines={1}>
                        {conversation.preview || 'Conversation'}
                      </Text>
                      <Text style={styles.listItemDetail}>
                        {new Date(conversation.updated_at).toLocaleString()}
                        {conversation.id === activeConversationId ? ' · OPEN' : ''}
                      </Text>
                    </Pressable>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel="Delete conversation"
                      onPress={() => removeConversation(conversation)}
                      style={styles.deleteButton}
                    >
                      <Text style={styles.deleteButtonText}>×</Text>
                    </Pressable>
                  </View>
                ))}
                <Pressable
                  accessibilityRole="button"
                  onPress={() => {
                    setIsLoadingItems(true);
                    fetchConversations(settings)
                      .then(setConversations)
                      .catch((cause: unknown) => {
                        setError(cause instanceof Error ? cause.message : 'Could not refresh history.');
                      })
                      .finally(() => setIsLoadingItems(false));
                  }}
                  style={styles.secondaryButton}
                >
                  <Text style={styles.secondaryButtonText}>Refresh history</Text>
                </Pressable>
              </View>
            )}

            {tab === 'memories' && (
              <View>
                <Text style={styles.sectionTitle}>MEMORIES YOU CHOOSE</Text>
                <Text style={styles.description}>
                  Memories are stored separately and are never inferred from chats. Add only
                  information you want saved; this phase does not automatically add memories to
                  AI prompts. The backend stores them in a local SQLite database that is not
                  encrypted by the app; do not save sensitive information.
                </Text>
                <Text style={styles.fieldLabel}>Memory</Text>
                <TextInput
                  accessibilityLabel="Memory content"
                  maxLength={1000}
                  multiline
                  onChangeText={setMemoryContent}
                  placeholder="For example: I prefer concise answers"
                  placeholderTextColor="#68778D"
                  style={[styles.field, styles.memoryInput]}
                  value={memoryContent}
                />
                <Text style={styles.fieldLabel}>Category</Text>
                <TextInput
                  maxLength={40}
                  onChangeText={setMemoryCategory}
                  placeholder="preference"
                  placeholderTextColor="#68778D"
                  style={styles.field}
                  value={memoryCategory}
                />
                <Pressable
                  accessibilityRole="checkbox"
                  accessibilityState={{ checked: memoryConsent }}
                  onPress={() => setMemoryConsent((current) => !current)}
                  style={styles.consentRow}
                >
                  <View style={[styles.checkbox, memoryConsent && styles.checkedBox]}>
                    {memoryConsent && <Text style={styles.checkmark}>✓</Text>}
                  </View>
                  <Text style={styles.consentText}>
                    I explicitly want JARVIS to save this memory.
                  </Text>
                </Pressable>
                <View style={styles.formActions}>
                  <Pressable
                    accessibilityRole="button"
                    disabled={isSavingMemory || !memoryConsent}
                    onPress={submitMemory}
                    style={[
                      styles.primaryButton,
                      styles.formSaveButton,
                      (!memoryConsent || isSavingMemory) && styles.disabledButton,
                    ]}
                  >
                    {isSavingMemory ? (
                      <ActivityIndicator color="#08131D" />
                    ) : (
                      <Text style={styles.primaryButtonText}>
                        {editingMemoryId ? 'Update memory' : 'Save memory'}
                      </Text>
                    )}
                  </Pressable>
                  {editingMemoryId && (
                    <Pressable onPress={resetMemoryForm} style={styles.cancelEditButton}>
                      <Text style={styles.secondaryButtonText}>Cancel edit</Text>
                    </Pressable>
                  )}
                </View>
                <View style={styles.separator} />
                {isLoadingItems && <ActivityIndicator color="#8FE0E6" />}
                {!isLoadingItems && memories.length === 0 && (
                  <Text style={styles.emptyState}>You have not saved any memories.</Text>
                )}
                {memories.map((memory) => (
                  <View key={memory.id} style={styles.memoryCard}>
                    <View style={styles.memoryCopy}>
                      <Text style={styles.memoryCategory}>{memory.category.toUpperCase()}</Text>
                      <Text style={styles.listItemTitle}>{memory.content}</Text>
                    </View>
                    <Pressable
                      accessibilityRole="button"
                      onPress={() => editMemory(memory)}
                      style={styles.editButton}
                    >
                      <Text style={styles.secondaryButtonText}>Edit</Text>
                    </Pressable>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel="Delete memory"
                      onPress={() => removeMemory(memory)}
                      style={styles.deleteButton}
                    >
                      <Text style={styles.deleteButtonText}>×</Text>
                    </Pressable>
                  </View>
                ))}
                <Pressable
                  accessibilityRole="button"
                  onPress={() => {
                    setIsLoadingItems(true);
                    fetchMemories(settings)
                      .then(setMemories)
                      .catch((cause: unknown) => {
                        setError(cause instanceof Error ? cause.message : 'Could not refresh memories.');
                      })
                      .finally(() => setIsLoadingItems(false));
                  }}
                  style={styles.secondaryButton}
                >
                  <Text style={styles.secondaryButtonText}>Refresh memories</Text>
                </Pressable>
              </View>
            )}

            {error ? (
              <Text accessibilityRole="alert" style={styles.error}>
                {error}
              </Text>
            ) : notice ? (
              <Text accessibilityLiveRegion="polite" style={styles.notice}>
                {notice}
              </Text>
            ) : null}
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    justifyContent: 'flex-end',
    backgroundColor: 'rgba(0, 0, 0, 0.68)',
  },
  sheet: {
    maxHeight: '92%',
    minHeight: '66%',
    backgroundColor: '#0B1320',
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    borderColor: '#263447',
    borderWidth: 1,
    paddingBottom: 24,
  },
  sheetHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 22,
    paddingTop: 24,
    paddingBottom: 16,
  },
  eyebrow: {
    color: '#80DCE3',
    fontSize: 9,
    fontWeight: '700',
    letterSpacing: 1.5,
  },
  title: {
    color: '#F3F6FB',
    fontSize: 22,
    fontWeight: '600',
    marginTop: 6,
  },
  closeButton: {
    width: 36,
    height: 36,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#172234',
    borderRadius: 12,
  },
  closeButtonText: {
    color: '#DDE5F0',
    fontSize: 25,
    lineHeight: 28,
  },
  tabs: {
    flexDirection: 'row',
    gap: 8,
    paddingHorizontal: 22,
    paddingBottom: 14,
  },
  tab: {
    flex: 1,
    alignItems: 'center',
    paddingVertical: 10,
    borderRadius: 11,
    backgroundColor: '#101B2A',
    borderWidth: 1,
    borderColor: '#1C2A3D',
  },
  activeTab: {
    backgroundColor: '#173142',
    borderColor: '#36788A',
  },
  tabLabel: {
    color: '#9BA8BA',
    fontSize: 11,
    fontWeight: '600',
  },
  activeTabLabel: {
    color: '#9AE3E8',
  },
  body: {
    paddingHorizontal: 22,
    paddingBottom: 28,
  },
  sectionTitle: {
    color: '#AAB7CA',
    fontSize: 10,
    fontWeight: '700',
    letterSpacing: 1.4,
  },
  description: {
    color: '#99A6B8',
    fontSize: 12,
    lineHeight: 19,
    marginTop: 9,
    marginBottom: 17,
  },
  fieldLabel: {
    color: '#CBD4E0',
    fontSize: 11,
    fontWeight: '600',
    marginBottom: 7,
    marginTop: 11,
  },
  field: {
    minHeight: 46,
    color: '#EDF2F8',
    fontSize: 13,
    backgroundColor: '#111C2B',
    borderWidth: 1,
    borderColor: '#26364B',
    borderRadius: 11,
    paddingHorizontal: 12,
    paddingVertical: 11,
  },
  memoryInput: {
    minHeight: 74,
    textAlignVertical: 'top',
  },
  primaryButton: {
    minHeight: 46,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#79D4DC',
    borderRadius: 12,
    marginTop: 15,
    paddingHorizontal: 14,
  },
  primaryButtonText: {
    color: '#0A1720',
    fontSize: 12,
    fontWeight: '700',
  },
  disabledButton: {
    opacity: 0.55,
  },
  noticeCard: {
    padding: 14,
    marginTop: 18,
    borderRadius: 13,
    backgroundColor: '#101B29',
    borderColor: '#203047',
    borderWidth: 1,
  },
  noticeTitle: {
    color: '#DCE6F1',
    fontSize: 12,
    fontWeight: '600',
  },
  noticeText: {
    color: '#95A3B5',
    fontSize: 11,
    lineHeight: 17,
    marginTop: 6,
  },
  listItem: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: '#1A2738',
  },
  listItemMain: {
    flex: 1,
    paddingRight: 10,
  },
  listItemTitle: {
    color: '#E1E8F1',
    fontSize: 12,
    lineHeight: 18,
    fontWeight: '500',
  },
  listItemDetail: {
    color: '#77869A',
    fontSize: 9,
    marginTop: 5,
  },
  deleteButton: {
    width: 32,
    height: 32,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#34202B',
    borderRadius: 10,
  },
  deleteButtonText: {
    color: '#FF9CAA',
    fontSize: 20,
    lineHeight: 23,
  },
  emptyState: {
    color: '#8491A4',
    fontSize: 11,
    paddingVertical: 18,
  },
  secondaryButton: {
    alignSelf: 'flex-start',
    paddingVertical: 10,
    paddingHorizontal: 13,
    marginTop: 12,
  },
  secondaryButtonText: {
    color: '#8DDCE4',
    fontSize: 11,
    fontWeight: '600',
  },
  consentRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    marginTop: 13,
  },
  checkbox: {
    width: 20,
    height: 20,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: '#4D6077',
    borderRadius: 6,
  },
  checkedBox: {
    backgroundColor: '#70C8D1',
    borderColor: '#70C8D1',
  },
  checkmark: {
    color: '#0B1520',
    fontSize: 14,
    fontWeight: '700',
  },
  consentText: {
    flex: 1,
    color: '#AAB7C7',
    fontSize: 11,
    lineHeight: 16,
  },
  formActions: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  formSaveButton: {
    flex: 1,
  },
  cancelEditButton: {
    paddingHorizontal: 10,
  },
  separator: {
    height: 1,
    backgroundColor: '#1D293A',
    marginVertical: 18,
  },
  memoryCard: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: '#1A2738',
  },
  memoryCopy: {
    flex: 1,
  },
  memoryCategory: {
    color: '#7FD5DC',
    fontSize: 8,
    fontWeight: '700',
    letterSpacing: 1,
    marginBottom: 5,
  },
  editButton: {
    paddingHorizontal: 7,
    paddingVertical: 8,
  },
  error: {
    color: '#FF9CAA',
    fontSize: 11,
    lineHeight: 17,
    marginTop: 13,
  },
  notice: {
    color: '#85DBCA',
    fontSize: 11,
    lineHeight: 17,
    marginTop: 13,
  },
});
