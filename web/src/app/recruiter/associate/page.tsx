'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useSession } from 'next-auth/react';
import { useRouter } from 'next/navigation';
import { api } from '@/lib/api';
import { PageHeader } from '@/components/shared/PageHeader';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Loader2, Send, Plus, MessageSquare } from 'lucide-react';
import { SessionSidebar } from '@/components/associate/SessionSidebar';
import { ConversationView } from '@/components/associate/ConversationView';
import { ApprovalPanel } from '@/components/associate/ApprovalPanel';

interface ConversationMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  ts: string;
  actions?: Array<{ type: string; status: string; result?: Record<string, any> }>;
  progress?: Record<string, unknown>;
}

export default function AssociatePage() {
  const router = useRouter();
  const { data: session, status } = useSession();
  const [sessions, setSessions] = useState<any[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const [currentSession, setCurrentSession] = useState<any | null>(null);
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pendingActions, setPendingActions] = useState<any[]>([]);
  const [outreachEnabled, setOutreachEnabled] = useState<boolean | null>(null);
  const [switchBusy, setSwitchBusy] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  // Redirect on auth state change
  useEffect(() => {
    if (status === 'unauthenticated') {
      router.push('/login');
    }
  }, [status, router]);

  const loadSessions = useCallback(async () => {
    try {
      const data = await api.listFrontDoorSessions();
      setSessions(data.sessions || []);
      if (data.sessions?.length > 0 && !currentSessionId) {
        setCurrentSessionId(data.sessions[0].session_id);
      }
    } catch (err) {
      console.error('Failed to load sessions:', err);
      setError('Failed to load sessions');
    }
  }, [currentSessionId]);

  const loadSessionDetail = useCallback(async (sessionId: string) => {
    try {
      const session = await api.getFrontDoorSession(sessionId);
      setCurrentSession(session);
      const transcript = (session.transcript || []).map((msg: any) => ({
        id: crypto.randomUUID(),
        role: msg.role as 'user' | 'assistant',
        content: msg.content,
        ts: msg.ts,
        actions: msg.actions,
        progress: msg.progress,
      }));
      setMessages(transcript);
      setError(null);
    } catch (err) {
      console.error('Failed to load session detail:', err);
      setError('Failed to load session');
    }
  }, []);

  const loadPendingActions = useCallback(async () => {
    try {
      const actions = await api.listPendingActions();
      setPendingActions(actions);
    } catch (err) {
      console.error('Failed to load pending actions:', err);
    }
  }, []);

  const loadCompany = useCallback(async () => {
    try {
      const company = await api.getMyCompany();
      if (company) setOutreachEnabled(company.outreach_enabled);
    } catch (err) {
      console.error('Failed to load company:', err);
    }
  }, []);

  const toggleOutreachSwitch = async () => {
    if (outreachEnabled === null || switchBusy) return;
    setSwitchBusy(true);
    try {
      const company = await api.setOutreachSwitch(!outreachEnabled);
      setOutreachEnabled(company.outreach_enabled);
    } catch (err) {
      console.error('Failed to set outreach switch:', err);
      setError('Failed to change the outreach kill switch');
    } finally {
      setSwitchBusy(false);
    }
  };

  // Load sessions on mount
  useEffect(() => {
    if (session?.user) {
      loadSessions();
      loadCompany();
      const refreshInterval = setInterval(() => {
        loadPendingActions();
      }, 30000);
      return () => {
        clearInterval(refreshInterval);
      };
    }
    return undefined;
  }, [session, loadSessions, loadPendingActions, loadCompany]);

  // Load session detail when selected
  useEffect(() => {
    if (currentSessionId) {
      loadSessionDetail(currentSessionId);
    }
  }, [currentSessionId, loadSessionDetail]);

  const createNewSession = async () => {
    const newSessionId = crypto.randomUUID();
    setCurrentSessionId(newSessionId);
    setMessages([]);
    setCurrentSession({
      session_id: newSessionId,
      stage: 'intake',
      brief: null,
      capability_profile: null,
      progress: { stage: 'intake', percent_complete: 0, missing_fields: [], next_question: null },
      transcript: [],
    });
  };

  const sendMessage = async () => {
    if (!input.trim() || !currentSessionId || loading) return;

    const userMessage = input.trim();
    setInput('');
    setLoading(true);
    setError(null);

    try {
      const response = await api.frontDoorChat(currentSessionId, userMessage);

      // Add user message
      const userEntry: ConversationMessage = {
        id: crypto.randomUUID(),
        role: 'user',
        content: userMessage,
        ts: new Date().toISOString(),
      };

      // Add assistant message with actions and progress
      const assistantEntry: ConversationMessage = {
        id: crypto.randomUUID(),
        role: 'assistant',
        content: response.response,
        ts: new Date().toISOString(),
        actions: response.actions,
        progress: response.progress,
      };

      setMessages((prev) => [...prev, userEntry, assistantEntry]);
      await loadSessions();
      await loadPendingActions();
    } catch (err) {
      console.error('Failed to send message:', err);
      setError(err instanceof Error ? err.message : 'Failed to send message');
    } finally {
      setLoading(false);
    }
  };

  if (status === 'loading') {
    return (
      <div className="flex h-screen items-center justify-center">
        <Loader2 className="h-8 w-8 animate-spin" />
      </div>
    );
  }

  return (
    <div className="flex flex-col h-screen">
      <PageHeader title="Associate Screen" />

      {outreachEnabled !== null && (
        <div
          className={`flex items-center justify-between px-4 py-2 text-sm border-b ${
            outreachEnabled ? 'bg-green-50 text-green-900' : 'bg-red-50 text-red-900'
          }`}
        >
          <span>
            {outreachEnabled
              ? 'Outreach is enabled — approved actions can send.'
              : 'Kill switch engaged — outreach is disabled. Approved actions will be blocked, not sent.'}
          </span>
          <Button
            size="sm"
            variant={outreachEnabled ? 'destructive' : 'default'}
            onClick={toggleOutreachSwitch}
            disabled={switchBusy}
          >
            {switchBusy ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : outreachEnabled ? (
              'Engage kill switch'
            ) : (
              'Re-enable outreach'
            )}
          </Button>
        </div>
      )}

      <div className="flex flex-1 overflow-hidden gap-4 p-4">
        {/* Left Sidebar */}
        <SessionSidebar
          sessions={sessions}
          currentSessionId={currentSessionId}
          onSelectSession={setCurrentSessionId}
          onNewSession={createNewSession}
        />

        {/* Main Conversation Area */}
        <div className="flex-1 flex flex-col">
          <ConversationView
            session={currentSession}
            messages={messages}
            messagesEndRef={messagesEndRef}
            error={error}
            loading={loading}
          />

          {/* Message Composer */}
          <Card className="p-4 border-t">
            <div className="flex gap-2">
              <Input
                placeholder="Type your message..."
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    sendMessage();
                  }
                }}
                disabled={loading || !currentSessionId}
              />
              <Button
                onClick={sendMessage}
                disabled={loading || !currentSessionId || !input.trim()}
              >
                {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
              </Button>
            </div>
          </Card>
        </div>

        {/* Right Approval Panel */}
        <ApprovalPanel
          pendingActions={pendingActions}
          onActionApproved={() => {
            loadPendingActions();
          }}
        />
      </div>
    </div>
  );
}
