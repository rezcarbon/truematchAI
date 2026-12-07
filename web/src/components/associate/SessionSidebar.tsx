import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Plus, MessageSquare } from 'lucide-react';
import { FrontDoorSessionSummary } from '@/lib/api';

interface SessionSidebarProps {
  sessions: FrontDoorSessionSummary[];
  currentSessionId: string | null;
  onSelectSession: (sessionId: string) => void;
  onNewSession: () => void;
}

export function SessionSidebar({
  sessions,
  currentSessionId,
  onSelectSession,
  onNewSession,
}: SessionSidebarProps) {
  return (
    <div className="w-64 flex flex-col gap-4 overflow-hidden">
      <Button onClick={onNewSession} className="w-full">
        <Plus className="h-4 w-4 mr-2" />
        New Conversation
      </Button>

      <div className="flex-1 overflow-y-auto">
        <div className="space-y-2">
          {sessions.length === 0 ? (
            <Card className="p-4 text-center text-sm text-gray-500">
              No conversations yet
            </Card>
          ) : (
            sessions.map((session) => (
              <button
                key={session.session_id}
                onClick={() => onSelectSession(session.session_id)}
                className={`w-full text-left p-3 rounded-lg transition-colors ${
                  currentSessionId === session.session_id
                    ? 'bg-blue-50 border border-blue-200'
                    : 'hover:bg-gray-50'
                }`}
              >
                <div className="flex items-center justify-between gap-2 mb-2">
                  <MessageSquare className="h-4 w-4 text-gray-400 flex-shrink-0" />
                  <Badge variant="outline" className="text-xs">
                    {session.stage}
                  </Badge>
                </div>
                <div className="font-medium text-sm truncate">{session.title}</div>
                <div className="text-xs text-gray-500 mt-1">
                  {session.message_count} messages
                </div>
                <div className="text-xs text-gray-400 mt-1">
                  {new Date(session.updated_at).toLocaleDateString()}
                </div>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
