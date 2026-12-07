'use client';

import { Card } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import { AlertCircle } from 'lucide-react';
import { useEffect } from 'react';
import { ActionResults } from './ActionResults';

interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  ts: string;
  actions?: Array<{ type: string; status: string; result?: Record<string, any> }>;
  progress?: Record<string, unknown>;
}

interface Session {
  session_id: string;
  stage: string;
  brief?: Record<string, unknown> | null;
  capability_profile?: Record<string, unknown> | null;
  progress?: {
    stage: string;
    percent_complete: number;
    missing_fields: string[];
    next_question: string | null;
  };
}

interface ConversationViewProps {
  session: Session | null;
  messages: Message[];
  messagesEndRef: React.RefObject<HTMLDivElement>;
  error: string | null;
  loading: boolean;
}

export function ConversationView({
  session,
  messages,
  messagesEndRef,
  error,
  loading,
}: ConversationViewProps) {
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, messagesEndRef]);

  if (!session) {
    return (
      <Card className="flex-1 flex items-center justify-center">
        <div className="text-center text-gray-500">
          <p>Select or create a conversation to begin</p>
        </div>
      </Card>
    );
  }

  return (
    <div className="flex-1 flex flex-col overflow-hidden">
      {/* Progress Header */}
      {session.progress && (
        <Card className="p-4 mb-4">
          <div className="flex items-center justify-between mb-2">
            <div>
              <h3 className="font-semibold capitalize">{session.progress.stage}</h3>
              <p className="text-sm text-gray-600">
                {session.progress.percent_complete}% complete
              </p>
            </div>
            {session.progress.next_question && (
              <p className="text-sm text-blue-600">{session.progress.next_question}</p>
            )}
          </div>
          <Progress value={session.progress.percent_complete} className="mb-2" />
          {session.progress.missing_fields?.length > 0 && (
            <p className="text-xs text-gray-500 mt-2">
              Missing: {session.progress.missing_fields.join(', ')}
            </p>
          )}
        </Card>
      )}

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {error && (
          <Card className="p-4 bg-red-50 border-red-200">
            <div className="flex gap-2 text-red-700">
              <AlertCircle className="h-5 w-5 flex-shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold">Error</p>
                <p className="text-sm">{error}</p>
              </div>
            </div>
          </Card>
        )}

        {messages.length === 0 ? (
          <div className="flex items-center justify-center h-full text-gray-500">
            <p>Start a conversation by typing a message below</p>
          </div>
        ) : (
          messages.map((message) => (
            <div
              key={message.id}
              className={`flex flex-col ${message.role === 'user' ? 'items-end' : 'items-start'}`}
            >
              <div
                className={`max-w-md p-3 rounded-lg ${
                  message.role === 'user'
                    ? 'bg-blue-500 text-white'
                    : 'bg-gray-100 text-gray-900'
                }`}
              >
                <p className="text-sm">{message.content}</p>
                <p className="text-xs mt-1 opacity-75">
                  {new Date(message.ts).toLocaleTimeString()}
                </p>

                {/* Render actions if present */}
                {message.actions && message.actions.length > 0 && (
                  <div className="mt-2 space-y-1">
                    {message.actions.map((action, idx) => (
                      <Badge
                        key={idx}
                        variant={
                          action.status === 'completed'
                            ? 'default'
                            : action.status === 'failed'
                              ? 'destructive'
                              : 'secondary'
                        }
                        className="text-xs"
                      >
                        {action.type}: {action.status}
                      </Badge>
                    ))}
                  </div>
                )}
              </div>
              {message.role === 'assistant' && (
                <ActionResults actions={message.actions} />
              )}
            </div>
          ))
        )}

        {loading && (
          <div className="flex justify-start">
            <div className="bg-gray-100 text-gray-900 p-3 rounded-lg">
              <div className="flex gap-1">
                <div className="w-2 h-2 bg-gray-500 rounded-full animate-bounce" />
                <div className="w-2 h-2 bg-gray-500 rounded-full animate-bounce delay-100" />
                <div className="w-2 h-2 bg-gray-500 rounded-full animate-bounce delay-200" />
              </div>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>
    </div>
  );
}
