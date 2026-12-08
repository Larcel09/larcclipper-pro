import { useMemo, useState } from 'react';
import { Film, LayoutGrid, List, Loader2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { studioApi } from '@/services/api';
import { useStudioStore, type StudioState } from '@/store/useStudioStore';

export function ProjectsScreen() {
  const { t } = useTranslation();
  const projects = useStudioStore((s) => s.projects);
  const pf = useStudioStore((s) => s.projectFilter);
  const patchProjectFilter = useStudioStore((s) => s.patchProjectFilter);
  const patchCreate = useStudioStore((s) => s.patchCreate);
  const setHighlightsResult = useStudioStore((s) => s.setHighlightsResult);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);
  const [openingSessionId, setOpeningSessionId] = useState<string | null>(null);

  const openSession = async (sessionDir?: string, projectId?: string) => {
    if (!sessionDir || !studioApi.isTauriRuntime()) {
      navigate('highlights');
      return;
    }
    if (openingSessionId) return;
    setOpeningSessionId(projectId || sessionDir);
    try {
      const loaded = await studioApi.loadSession(sessionDir);
      const isLocal = loaded.metadata.source === 'local';
      patchCreate({
        sourceTab: isLocal ? 'local' : 'youtube',
        url: loaded.metadata.url,
        localFileName: isLocal ? loaded.metadata.url : '',
        metadata: loaded.metadata
      });
      setHighlightsResult(loaded.highlights, loaded.metadata, {
        id: loaded.sessionId,
        dir: loaded.sessionDir,
        segments: loaded.segments,
        words: loaded.words,
        proxyPath: loaded.proxyPath,
        thumbs: loaded.thumbs
      });
      navigate('highlights');
    } catch (err) {
      pushToast(String(err), 'danger');
    } finally {
      setOpeningSessionId(null);
    }
  };

  const filtered = useMemo(() => {
    const q = pf.query.trim().toLowerCase();
    return projects.filter((p) => {
      if (q && !p.title.toLowerCase().includes(q) && !p.channel.toLowerCase().includes(q)) {
        return false;
      }
      if (pf.status === 'analyzed' && p.renderedCount > 0) return false;
      if (pf.status === 'partial' && (p.renderedCount === 0 || p.renderedCount >= p.clipsCount)) {
        return false;
      }
      if (pf.status === 'done' && p.renderedCount < p.clipsCount) return false;
      return true;
    });
  }, [projects, pf.query, pf.status]);

  const filters: { id: StudioState['projectFilter']['status']; label: string }[] = [
    { id: 'all', label: t('projects.filterAll') },
    { id: 'analyzed', label: t('projects.filterAnalyzed') },
    { id: 'partial', label: t('projects.filterPartial') },
    { id: 'done', label: t('projects.filterDone') }
  ];

  return (
    <div className="page-scroll">
      <div className="page-container flex flex-col gap-5">
        <div className="flex items-end justify-between gap-4 flex-wrap">
          <div>
            <h1 className="h1">{t('projects.title')}</h1>
            <p className="muted mt-1 mb-0" style={{ fontSize: 13.5 }}>
              {t('projects.subtitle')}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <input
              type="search"
              className="input input-sm"
              style={{ width: 260, borderRadius: 999 }}
              value={pf.query}
              onChange={(e) => patchProjectFilter({ query: e.target.value })}
              placeholder={t('projects.searchPh')}
            />
            <div className="segmented">
              <button
                type="button"
                className={`segmented-btn${pf.view === 'grid' ? ' is-active' : ''}`}
                aria-label="Grid"
                onClick={() => patchProjectFilter({ view: 'grid' })}
              >
                <LayoutGrid size={14} />
              </button>
              <button
                type="button"
                className={`segmented-btn${pf.view === 'list' ? ' is-active' : ''}`}
                aria-label="List"
                onClick={() => patchProjectFilter({ view: 'list' })}
              >
                <List size={14} />
              </button>
            </div>
          </div>
        </div>

        <div className="chip-row">
          {filters.map((st) => (
            <button
              key={st.id}
              type="button"
              className={`chip${pf.status === st.id ? ' is-active' : ''}`}
              onClick={() => patchProjectFilter({ status: st.id })}
            >
              {st.label}
            </button>
          ))}
        </div>

        {filtered.length === 0 ? (
          <div className="state-box">
            <div className="state-icon">
              <Film size={22} />
            </div>
            <strong>{t('projects.emptyTitle')}</strong>
            <span className="muted" style={{ fontSize: 12.5 }}>
              {t('projects.emptyDesc')}
            </span>
            <button type="button" className="btn btn-primary btn-sm btn-pill" onClick={() => navigate('create')}>
              {t('create.title')}
            </button>
          </div>
        ) : pf.view === 'grid' ? (
          <div className="projects-grid">
            {filtered.map((p) => {
              const badgeCls =
                p.renderedCount >= p.clipsCount && p.clipsCount > 0
                  ? 'badge-success'
                  : p.renderedCount > 0
                  ? 'badge-accent'
                  : '';
              const statusTxt =
                p.renderedCount >= p.clipsCount && p.clipsCount > 0
                  ? t('projects.filterDone')
                  : p.renderedCount > 0
                  ? `${p.renderedCount}/${p.clipsCount} rendered`
                  : t('projects.filterAnalyzed');
              const isOpening = openingSessionId === p.id;
              return (
                <article
                  key={p.id}
                  className="project-card"
                  aria-busy={isOpening}
                  style={isOpening ? { opacity: 0.78 } : undefined}
                  onClick={() => void openSession(p.sessionDir, p.id)}
                >
                  <div className="project-thumb-16-9">
                    {p.thumb ? (
                      <img src={p.thumb} alt={p.title} />
                    ) : (
                      <div className="flex items-center justify-center w-full h-full muted">
                        <Film size={26} />
                      </div>
                    )}
                    <span className="thumb-duration">{p.duration}</span>
                  </div>
                  <div className="p-3.5 flex flex-col gap-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="muted" style={{ fontSize: 11.5 }}>
                        {p.channel} · {p.date}
                      </span>
                      <span className={`badge ${badgeCls}`}>{statusTxt}</span>
                    </div>
                    <strong style={{ fontSize: 14, lineHeight: 1.35 }}>{p.title}</strong>
                    <div className="flex items-center justify-between pt-2" style={{ borderTop: '1px solid var(--border-subtle)' }}>
                      <span className="mono muted" style={{ fontSize: 11.5 }}>
                        {p.clipsCount} clips · {p.source.toUpperCase()}
                      </span>
                      <span
                        className="inline-flex items-center gap-1"
                        style={{ fontSize: 12, fontWeight: 600, color: 'var(--accent-text)' }}
                      >
                        {isOpening ? (
                          <>
                            <Loader2 size={12} className="animate-spin" />
                            {t('projects.opening')}
                          </>
                        ) : (
                          `${t('projects.openWorkspace')} →`
                        )}
                      </span>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t('projects.colProject')}</th>
                  <th>{t('projects.colSource')}</th>
                  <th>{t('projects.colDuration')}</th>
                  <th>{t('projects.colProgress')}</th>
                  <th>{t('projects.colDate')}</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((p) => {
                  const isOpening = openingSessionId === p.id;
                  return (
                  <tr
                    key={p.id}
                    className="cursor-pointer"
                    aria-busy={isOpening}
                    style={isOpening ? { opacity: 0.78 } : undefined}
                    onClick={() => void openSession(p.sessionDir, p.id)}
                  >
                    <td>
                      <strong>{p.title}</strong>
                      <div className="muted text-xs">{p.channel}</div>
                    </td>
                    <td>
                      <span className="badge">{p.source.toUpperCase()}</span>
                    </td>
                    <td className="mono">{p.duration}</td>
                    <td>
                      <span className="badge badge-accent">
                        {isOpening ? t('projects.opening') : `${p.renderedCount}/${p.clipsCount} clips`}
                      </span>
                    </td>
                    <td className="mono muted">{p.date}</td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
