"""Prediction Lab Windows desktop interface (Python/Tk)."""
import sqlite3, csv, datetime as dt, json, os, sys, time, tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog, simpledialog
from engine import Engine, DEFAULT, ASSETS, DURATIONS
from rendering import RetainedCanvas

BG='#0d1522'; PANEL='#172536'; BORDER='#2a3d52'; FG='#edf4fa'; MUTED='#a1b4c9'; GREEN='#56d8ae'; RED='#ff9b9f'; BLUE='#8bbcff'
DATA=Path(os.getenv('LOCALAPPDATA',str(Path.home()/'.local/share')))/'PredictionLab'; DATA.mkdir(parents=True,exist_ok=True)

def origin(t): return 'MANUAL' if json.loads(t['detail']).get('entry_type')=='manual' else 'BOT'
def usd(n): return f'${n:,.2f}'
def pct(n): return '—' if n is None else f'{100*n:.1f}%'
def fmt_time(t): return dt.datetime.fromtimestamp(t).strftime('%H:%M:%S')
def countdown(s):
    s=max(0,s)
    return f'00:{s:04.1f}' if s<59.9 else f'{int(s)//60:02d}:{int(s)%60:02d}'

def forecast_label(m,side='UP',now=None):
    p=m.get('display_prob')
    if p is None:return '—'
    if side=='DOWN':p=1-p
    status=m.get('forecast_status')
    if status=='live':return pct(p)
    if status=='partial':return pct(p)+' ~'
    if status=='last_known':
        age=max(0,(time.time() if now is None else now)-m['forecast_at'])
        return f'{pct(p)} ({age:.0f}s old)'
    return '—'

def forecast_source_label(m,now=None):
    status=m.get('forecast_status')
    if status=='live':return 'LIVE MODEL'
    if status=='partial':
        age=max(0,(time.time() if now is None else now)-m['forecast_at'])
        return m.get('forecast_source','Partial estimate').upper()+f' ~ {age:.0f}s'
    if status=='last_known':
        age=max(0,(time.time() if now is None else now)-m['forecast_at'])
        return f'LAST KNOWN · {age:.0f}s OLD'
    return 'NO FORECAST INPUTS'


class App(tk.Tk):
    def __init__(self):
        super().__init__(); self.title('Prediction Lab 5.5 | Probability Research'); self.geometry('1450x900'); self.minsize(1180,800); self.configure(bg=BG); self.protocol('WM_DELETE_WINDOW',self.close); self.e=Engine(DATA/'journal.sqlite3'); self.e.start(); self.loaded=False; self.loaded_session=None; self.last_session_count=0; self.state={}; self.notice_session=None; self.seen={}; self.notice_queue=[]; self.notice_until=0; self.last_marks={}; self.event_cache=[]
        s=ttk.Style(self); s.theme_use('clam'); s.configure('.',background=BG,foreground=FG,font=('Segoe UI',10)); s.configure('TFrame',background=BG); s.configure('Panel.TFrame',background=PANEL); s.configure('TLabel',background=BG,foreground=FG); s.configure('Muted.TLabel',foreground=MUTED); s.configure('Panel.TLabel',background=PANEL,foreground=MUTED); s.configure('Big.TLabel',background=PANEL,foreground=FG,font=('Segoe UI',20,'bold')); s.configure('TButton',background=PANEL,foreground=FG,bordercolor=BORDER,padding=8,relief='flat'); s.map('TButton',background=[('active','#294359')]); s.configure('Accent.TButton',background='#19664f',foreground='white'); s.map('Accent.TButton',background=[('active','#29886a')]); s.configure('TCheckbutton',background=BG,foreground=FG); s.map('TCheckbutton',background=[('active',BG)]); s.configure('TEntry',fieldbackground=PANEL,foreground=FG,insertcolor=FG,bordercolor=BORDER,relief='flat',padding=3); s.configure('TCombobox',fieldbackground=PANEL,foreground=FG); s.map('TCombobox',fieldbackground=[('readonly',PANEL)],foreground=[('readonly',FG)]); s.configure('TScrollbar',background=PANEL,troughcolor=BG,bordercolor=BG,arrowcolor=MUTED,relief='flat'); s.configure('TNotebook',background=BG,borderwidth=0); s.configure('TNotebook.Tab',background=PANEL,foreground=MUTED,padding=(7,8)); s.map('TNotebook.Tab',background=[('selected','#2c4157')],foreground=[('selected',FG)]); s.configure('Treeview',background=PANEL,fieldbackground=PANEL,foreground=FG,rowheight=30,borderwidth=0); s.configure('Treeview.Heading',background='#223246',foreground=FG,font=('Segoe UI',9,'bold'),borderwidth=0,relief='flat',padding=(7,5)); s.map('Treeview',background=[('selected','#31566a')]);
        header=ttk.Frame(self,padding=(20,12)); header.pack(fill='x'); ttk.Label(header,text='Prediction Lab 5.5',font=('Segoe UI',22,'bold')).pack(side='left'); ttk.Label(header,text='   Probability Research   /   Paper research',style='Muted.TLabel').pack(side='left'); self.run_label=ttk.Label(header,text='INITIALIZING',foreground=BLUE,font=('Segoe UI',11,'bold')); self.run_label.pack(side='right')
        config=ttk.Frame(self,padding=(20,0,20,10)); config.pack(fill='x'); self.vars={k:tk.StringVar(value=str(DEFAULT[k])) for k in ('wallet','risk','drawdown','edge','delay','minimum','min_roi','min_profit','take_profit','paper_target_pct','paper_min_edge_pp','paper_reentry_ms','forward_min_pct','forward_exposure_pct')}; self.stopvar=tk.BooleanVar(value=False); self.av={a:tk.BooleanVar(value=True) for a in ASSETS}; self.dv={n:tk.BooleanVar(value=True) for n in DURATIONS}
        row=ttk.Frame(config); row.pack(fill='x');
        for key,label,w in [('wallet','New wallet ($)',12)]:
            group=ttk.Frame(row); group.pack(side='left',padx=(0,12)); ttk.Label(group,text=label,style='Muted.TLabel').pack(anchor='w'); ttk.Entry(group,textvariable=self.vars[key],width=w).pack(anchor='w')
        self.sizing_var=tk.StringVar(value=DEFAULT['paper_sizing'])
        mode=ttk.Frame(row);mode.pack(side='left',padx=(0,12));ttk.Label(mode,text='Bot paper sizing',style='Muted.TLabel').pack(anchor='w')
        ttk.Combobox(mode,textvariable=self.sizing_var,values=('Target allocation','Legacy adaptive','Adaptive risk'),state='readonly',width=18).pack(anchor='w')
        for key,label in [('paper_target_pct','Target % cash'),('paper_min_edge_pp','Min edge (pp)')]:
            group=ttk.Frame(row);group.pack(side='left',padx=(0,12))
            ttk.Label(group,text=label,style='Muted.TLabel').pack(anchor='w')
            ttk.Entry(group,textvariable=self.vars[key],width=10).pack(anchor='w')
        buttons=ttk.Frame(row); buttons.pack(side='right',pady=(14,0)); ttk.Button(buttons,text='Start / Apply',style='Accent.TButton',command=self.start_sim).pack(side='left',padx=3); ttk.Button(buttons,text='Pause',command=lambda:self.e.commands.put(('pause',None))).pack(side='left',padx=3); ttk.Button(buttons,text='New wallet',command=self.new_sim).pack(side='left',padx=3)
        row2=ttk.Frame(config); row2.pack(fill='x',pady=(8,0)); ttk.Label(row2,text='ASSETS',style='Muted.TLabel').pack(side='left',padx=(0,5));
        for a,v in self.av.items(): ttk.Checkbutton(row2,text=a,variable=v).pack(side='left',padx=4)
        ttk.Label(row2,text='   DURATION',style='Muted.TLabel').pack(side='left',padx=5)
        for n,v in self.dv.items(): ttk.Checkbutton(row2,text=DURATIONS[n],variable=v).pack(side='left',padx=4)
        
        ttk.Label(row2,text='Research session',style='Muted.TLabel').pack(side='left',padx=(20,5)); self.session_var=tk.StringVar(); self.combo=ttk.Combobox(row2,textvariable=self.session_var,state='readonly',width=25); self.combo.pack(side='left'); self.combo.bind('<<ComboboxSelected>>',self.select_session)
        ttk.Button(row2,text='Backup database',command=self.backup_database).pack(side='right'); ttk.Button(row2,text='Export trades',command=self.export).pack(side='right'); ttk.Button(row2,text='Export history',command=self.export_history).pack(side='right')
        policy=ttk.Frame(config); policy.pack(fill='x',pady=(6,0)); self.scale_var=tk.BooleanVar(value=DEFAULT['paper_scale_in'])
        ttk.Checkbutton(policy,text='Allow scale-ins (experimental)',variable=self.scale_var).pack(side='left')
        ttk.Label(policy,text='Re-entry confirmation (ms)',style='Muted.TLabel').pack(side='left',padx=(18,6))
        ttk.Entry(policy,textvariable=self.vars['paper_reentry_ms'],width=8).pack(side='left')
        self.policy_var=tk.StringVar(value=DEFAULT['paper_policy']); self.logging_var=tk.StringVar(value=DEFAULT['logging_profile'])
        settings=ttk.Frame(config); settings.pack(fill='x',pady=(6,0))
        ttk.Label(settings,text='Paper strategy',style='Muted.TLabel').pack(side='left',padx=(0,6))
        ttk.Combobox(settings,textvariable=self.policy_var,values=('5.1 baseline','Value aware (experimental)','Adaptive decision (experimental)','Forward intelligence (experimental)'),state='readonly',width=36).pack(side='left')
        ttk.Label(settings,text='Logging',style='Muted.TLabel').pack(side='left',padx=(18,6))
        ttk.Combobox(settings,textvariable=self.logging_var,values=('Balanced','Lightweight','Research'),state='readonly',width=14).pack(side='left')
        ttk.Label(settings,text='Start / Apply to save • paper only',style='Muted.TLabel').pack(side='left',padx=12)
        self.execution_health=ttk.Label(policy,text='Awaiting feed status',style='Muted.TLabel'); self.execution_health.pack(side='right')
        cards=ttk.Frame(self,padding=(20,0)); cards.pack(fill='x'); self.metrics={}; self.metric_labels={}
        for i,(key,label) in enumerate([('equity','PAPER EQUITY'),('cash','AVAILABLE CASH'),('pnl','REALIZED P/L'),('deployed','DEPLOYED COST'),('unrealized','OPEN P/L'),('payout','MAX PAYOUT'),('potential','MAX NET GAIN')]):
            box=ttk.Frame(cards,style='Panel.TFrame',padding=12); box.grid(row=0,column=i,sticky='nsew',padx=(0,6)); cards.columnconfigure(i,weight=1); self.metric_labels[key]=ttk.Label(box,text=label,style='Panel.TLabel'); self.metric_labels[key].pack(anchor='w'); self.metrics[key]=ttk.Label(box,text='—',style='Big.TLabel'); self.metrics[key].pack(anchor='w',pady=(3,0))
        self.notebook=ttk.Notebook(self); self.notebook.pack(fill='both',expand=True,padx=20,pady=12)
        dashboard=self.tab('Overview'); self.activity_strip=ttk.Label(dashboard,text='No new paper trades',font=('Segoe UI',11,'bold'),foreground=BLUE); self.activity_strip.pack(fill='x',pady=(3,4)); self.overview_chart=tk.Canvas(dashboard,bg=PANEL,height=118,highlightthickness=0); self.overview_chart.pack(fill='x',pady=(0,6)); self.visual=tk.Canvas(dashboard,bg=BG,highlightthickness=0); self.retained_visual=RetainedCanvas(self.visual); self.activity_list=tk.Listbox(dashboard,height=4,bg=PANEL,fg=FG,highlightthickness=0,font=('Segoe UI',10)); self.activity_list.pack(side='bottom',fill='x',pady=(4,0)); self.visual_scroll=ttk.Scrollbar(dashboard,orient="vertical",command=self.visual.yview); self.visual_scroll.pack(side="right",fill="y"); self.visual.configure(yscrollcommand=self.visual_scroll.set,yscrollincrement=12); self.visual.pack(fill='both',expand=True); self.visual.bind('<MouseWheel>',lambda e:self.visual.yview_scroll(-int(e.delta/40),'units'));  self.visual.bind('<Configure>',lambda e:self.draw_visual(self.state) if self.state.get('markets') else None); dashboard=self.tab('Positions'); self.notice=ttk.Label(dashboard,text='Paper trading only · no real orders',font=('Segoe UI',12,'bold'),foreground=MUTED); self.notice.pack(fill='x',pady=(0,8))
        ttk.Label(dashboard,text='Trade candidates · strongest eligible signals first',font=('Segoe UI',12,'bold')).pack(anchor='w',pady=(0,4))
        self.candidates=self.tree(dashboard,[('asset','Market',95),('side','Side',65),('left','Time left',75),('ask','Ask',65),('prob','Model',70),('edge','Edge / min',115),('budget','Budget if eligible',115),('reason','Decision / next requirement',350)],height=5)
        ttk.Label(dashboard,text='Active positions · ~ indicates a partial-data forecast; missing bid is not a missing forecast',font=('Segoe UI',12,'bold')).pack(anchor='w',pady=(10,4))
        self.positions=self.tree(dashboard,[('asset','Market',95),('side','Side',65),('left','Time left',100),('cost','Invested',85),('entry','Entry',65),('bid','Live bid',85),('forecast','Current model P',135),('pnl','Open P/L',90),('payout','Max payout',95),('gain','Max gain',90)],height=5)
        actions=ttk.Frame(dashboard); actions.pack(fill='x')
        for fraction,label in ((.25,'Sell 25%'),(.5,'Sell 50%'),(1.,'Sell selected lot')):
            ttk.Button(actions,text=label,command=lambda f=fraction:self.sell_selected(f)).pack(side='left',padx=3)
        ttk.Label(dashboard,text='Recent paper activity',font=('Segoe UI',12,'bold')).pack(anchor='w',pady=(10,4))
        self.events=self.tree(dashboard,[('time','Entry time',90),('asset','Market',100),('side','Side',65),('action','Status',145),('amount','Invested',95),('pnl','Realized P/L',110)],height=4,expand=True)
        live=self.tab('Decisions'); self.market_tree=self.tree(live,[('asset','Asset',65),('minutes','Duration',65),('left','Remaining',80),('spot','Spot proxy ($)',115),('target','Price to beat ($)',115),('up','Up ask',80),('down','Down ask',80),('model','UP forecast',130),('forecast_source','Forecast state',200),('edge','Net edge',75),('age','Book age',80),('reason','Decision',245)],height=7)
        self.market_tree.bind('<<TreeviewSelect>>',self.market_detail); self.detail=ttk.Label(live,text='Select a market for source and model details.',wraplength=1050,style='Muted.TLabel'); self.detail.pack(fill='x',pady=(8,5)); self.inspector=tk.Text(live,height=8,bg=PANEL,fg=FG,insertbackground=FG,relief='flat',wrap='word',font=('Segoe UI',10),padx=12,pady=8,state='disabled'); self.inspector.pack(fill='both',expand=True,pady=(0,8)); ttk.Label(live,text='Portfolio equity · mark to bid when available',font=('Segoe UI',11,'bold')).pack(anchor='w'); self.chart=tk.Canvas(live,bg=PANEL,height=160,highlightthickness=0); self.chart.pack(fill='both',expand=True,pady=(5,0));
        tape=self.tab('Tape'); ttk.Label(tape,text='Public Polymarket WebSocket executions · observed live; not our paper trades',style='Muted.TLabel').pack(anchor='w',pady=(0,8)); self.tape=self.tree(tape,[('time','Exchange time',125),('asset','Asset',100),('duration','Market duration',120),('outcome','Outcome',100),('side','Trade side',100),('price','Price',120),('size','Shares',130)],height=20,expand=True)
        history=self.tab('Journal'); self.trade_tree=self.tree(history,[('time','Entry time',90),('asset','Asset',60),('duration','Duration',70),('side','Side',65),('quote','Quote',70),('avg','Fill avg',75),('qty','Shares',90),('risk','Total risk',100),('fees','Fees',80),('prob','Model P',85),('outcome','Outcome',90),('pnl','P/L',100),('roi','ROI %',80),('slug','Market',250)],height=18,expand=True); self.trade_tree.bind('<<TreeviewSelect>>',self.trade_detail); self.trade_info=ttk.Label(history,text='Select a position to inspect the recorded decision and realized fill.',wraplength=1150,style='Muted.TLabel'); self.trade_info.pack(fill='x',pady=8)
        stats=self.tab('Performance'); self.stat_summary=ttk.Label(stats,text='Awaiting resolved predictions',font=('Segoe UI',13,'bold')); self.stat_summary.pack(anchor='w',pady=(0,8)); self.perf=self.tree(stats,[('label','Group',150),('n','Settled',100),('wins','Win rate',130),('pnl','Net result',150),('fees','Fees paid',150)],height=7); ttk.Label(stats,text='Calibration · one fixed-window prediction per enabled market (including no-trade markets)',font=('Segoe UI',11,'bold')).pack(anchor='w',pady=(12,6)); self.cal=self.tree(stats,[('range','Forecast Up band',180),('n','Samples',100),('forecast','Mean forecast',150),('actual','Actual Up frequency',180)],height=5); ttk.Label(stats,text='Lower Brier score is better. The baseline is the live contract midpoint; calibration needs many resolved predictions.',style='Muted.TLabel',wraplength=1000).pack(anchor='w',pady=8)
        research_tab=self.tab('Strategies'); ttk.Button(research_tab,text="Replay recorded session",command=self.replay_session).pack(anchor="e"); ttk.Label(research_tab,text='Independent $1,000 shadow wallets · realized results, not live wallet funds').pack(anchor='w'); self.research_tree=self.tree(research_tab,[('strategy','Strategy',160),('entries','Entries',100),('closed','Closed',100),('wins','Wins',100),('pnl','Realized P/L',130),('risk','Open cost',130),('pf','Profit factor',100),('roi','Mean ROI',100),('hold','Mean hold (s)',110),('missed','Mean missed P/L',130)],height=10)
        ttk.Label(research_tab,text='Matched edge and forward experiments: isolated research wallets; hold and managed exits. One entry per market per wallet. No automatic promotion.',style='Muted.TLabel',wraplength=1000).pack(anchor='w',pady=8)
        trader=self.tab('Public data'); self.trader_status=ttk.Label(trader,text='Loading public leaderboard',style='Muted.TLabel'); self.trader_status.pack(anchor='w',pady=5); self.leader=self.tree(trader,[('rank','Rank',65),('name','Public user',180),('pnl','Reported P&L',150),('volume','Volume',150),('wallet','Public address',390)],height=10); ttk.Label(trader,text='Recent public market trades · feed may be delayed or restricted',font=('Segoe UI',11,'bold')).pack(anchor='w',pady=(12,6)); self.activity=self.tree(trader,[('time','Time',100),('name','Trader',240),('side','Side',70),('outcome','Outcome',90),('price','Price',80),('size','Shares',100),('market','Condition / market',340)],height=9,expand=True)
        lab=self.tab('Learning lab')
        ttk.Label(lab,text='Forecast validation  /  chronological holdout',font=('Segoe UI',14,'bold')).pack(anchor='w',pady=(0,6))
        ttk.Label(lab,text='One forecast per market across wallets. Fit on earlier resolved markets; evaluate later examples. No automatic promotion.',wraplength=1000,style='Muted.TLabel').pack(anchor='w',pady=(0,8))
        self.validation_tree=self.tree(lab,[('duration','Duration',95),('unique','Unique markets',110),('train','Fit',65),('test','Holdout',75),('weight','Model weight',105),('candidate','Candidate Brier',125),('current','Current Brier',115),('baseline','Market Brier',115),('status','Assessment',200)],height=3)
        ttk.Label(lab,text='Post-trade review  /  most recent 250 closed lots',font=('Segoe UI',14,'bold')).pack(anchor='w',pady=(16,5))
        ttk.Label(lab,text='Hold comparison uses official outcomes when known and the same lot size/entry cost. Positive exit delta means sale beat holding; missing resolution is not inferred.',wraplength=1050,style='Muted.TLabel').pack(anchor='w',pady=(0,6))
        self.review_tree=self.tree(lab,[('market','Market',90),('side','Side',65),('actor','Entry / exit',120),('entry','Fill',65),('cost','Cost incl. fee',100),('pnl','Realized',85),('roi','ROI',65),('hold','Hold P/L',85),('delta','Exit delta',85),('correct','Direction',80),('reason','Exit rule',230)],height=9,expand=True)
        self.review_summary=ttk.Label(lab,text='Waiting for closed lots',style='Muted.TLabel',wraplength=1050); self.review_summary.pack(fill='x',pady=4)
        self.review_tree.bind('<<TreeviewSelect>>',self.review_detail)
        self.review_info=ttk.Label(lab,text='Select a lot to inspect entry and exit diagnostics. Partial closes show allocated cost, not the whole original purchase.',style='Muted.TLabel',wraplength=1050); self.review_info.pack(fill='x',pady=6)
        decisions=self.tab('Review')
        self.usage_label=ttk.Label(decisions,text='Loading session purchase metrics',font=('Segoe UI',12,'bold')); self.usage_label.pack(anchor='w',pady=(0,8))
        ttk.Label(decisions,text='Entry / edge / exit performance · closed lots, all session history',style='Muted.TLabel').pack(anchor='w')
        self.breakdown_tree=self.tree(decisions,[('type','Group',80),('name','Strategy / band',305),('n','Lots',65),('win','Win rate',95),('cost','Cost incl. fee',120),('pnl','Net P/L',100),('roi','Cost ROI',85),('pf','Profit factor',95)],height=8,expand=True)
        ttk.Label(decisions,text='Why opportunities did not execute',font=('Segoe UI',12,'bold')).pack(anchor='w',pady=(12,4))
        ttk.Label(decisions,text='Last 5,000 audit decisions: one latest snapshot per market/reason; groups overlap. Resolved direction is not a simulated fill or profit.',style='Muted.TLabel',wraplength=1000).pack(anchor='w',pady=(0,6))
        self.opportunity_tree=self.tree(decisions,[('reason','Reason',390),('markets','Markets',90),('positive','Positive edge',115),('resolved','Resolved edge',115),('correct','Correct direction',125)],height=7,expand=True)
        intelligence_tab=self.tab('Adaptive')
        ttk.Label(intelligence_tab,text='Opportunity ranking',font=('Segoe UI',14,'bold')).pack(anchor='w')
        self.ranking_label=ttk.Label(intelligence_tab,text='Ranks apply only to confirmed adaptive candidates.',style='Muted.TLabel');self.ranking_label.pack(anchor='w',pady=(3,8))
        self.ranking_tree=self.tree(intelligence_tab,[('market','Market',100),('rank','Rank',60),('score','Score',80),('prob','Conservative P',125),('budget','Budget',95),('memory','Purchases',90),('pnl','Market P/L',100),('reason','Decision',300),('health','Feed state / age',170)],height=9,expand=True)
        ttk.Label(intelligence_tab,text='Asset / duration validation',font=('Segoe UI',14,'bold')).pack(anchor='w',pady=(12,3))
        self.profile_tree=self.tree(intelligence_tab,[('market','Profile',110),('n','Markets',75),('fit','Fit',65),('holdout','Holdout',75),('weight','Candidate weight',130),('candidate','Candidate Brier',125),('model','Model Brier',110),('baseline','Market Brier',110),('reason','Assessment',250)],height=8,expand=True)
        ttk.Label(intelligence_tab,text='Candidates are diagnostic; no automatic policy promotion.',style='Muted.TLabel').pack(anchor='w')
        forecast_tab=self.tab('Forward')
        ttk.Label(forecast_tab,text='Forward value / fixed review horizon',font=('Segoe UI',14,'bold')).pack(anchor='w')
        ttk.Label(forecast_tab,text='Experimental spot scenarios, not calibrated target-hit odds. Prices are estimated future bids, not executable quotes.',style='Muted.TLabel',wraplength=1100).pack(anchor='w',pady=(3,8))
        self.forward_tree=self.tree(forecast_tab,[('market','Market',95),('side','Side',50),('time','Review (s)',88),('cost','Entry incl fee',100),('price','Expected net bid',115),('settle','Settlement P',100),('low','Low bid',80),('high','High bid',80),('target','Target bid',80),('chance','P at review',85),('edge','Value edge',85),('budget','Budget',90),('reason','Decision',260)],height=13,expand=True)
        self.forward_risk=ttk.Label(forecast_tab,text='',style='Muted.TLabel'); self.forward_risk.pack(anchor='w',pady=8)
        paths=self.tab('Probabilities')
        ttk.Label(paths,text='Bid-path scenarios / target and rebound probabilities',font=('Segoe UI',14,'bold')).pack(anchor='w')
        ttk.Label(paths,text='Simulated path odds (unvalidated) versus observed historical quote paths. Target gains are relative to the displayed bid, not realized ROI or guaranteed fills. Break-even uses held cost or a hypothetical purchase at the ask, including modeled fees. Median hit time is conditional on a hit.',style='Muted.TLabel',wraplength=1100).pack(anchor='w',pady=(3,8))
        self.path_tree=self.tree(paths,[('market','Market',90),('side','Side',55),('source','Source',210),('bid','Ref bid',75),('horizon','Horizon s',85),('p3','+3¢',70),('p5','+5¢',70),('p10','+10¢',70),('p20','+20¢',70),('down','−5¢',70),('eta','+5¢ median s',110),('range','Median low / peak',125),('break','Break-even bid',130),('recover','P break-even',100)],height=9,expand=True)
        ttk.Label(paths,text='Chronological empirical validation · one market group per split',font=('Segoe UI',12,'bold')).pack(anchor='w',pady=(8,3))
        self.path_validation=self.tree(paths,[('market','Asset / period',125),('unique','Markets',80),('fit','Fit',65),('holdout','Holdout',85),('censor','Censored windows',135),('rise','+5¢ candidate / ref',170),('fall','−5¢ candidate / ref',170),('sim','+5¢ scenario Brier (n)',160),('reason','Assessment',260)],height=8,expand=True)
        controls=self.tab('Risk')
        ttk.Label(controls,text='Paper risk and execution settings',font=('Segoe UI',15,'bold')).pack(anchor='w',pady=(0,10))
        for k,label in [('risk','Maximum position (% cash, capped at 8%)'),('drawdown','Drawdown pause (%)'),('edge','Scale-in edge floor (%)'),('delay','Entry confirmation (ms)'),('minimum','Minimum purchase ($)'),('min_roi','Minimum potential settlement ROI (%)'),('min_profit','Minimum potential settlement profit ($)'),('take_profit','Trailing protection activation ROI (%)'),('forward_min_pct','Forward minimum purchase (% equity)'),('forward_exposure_pct','Forward portfolio cap (% equity)')]:
            row=ttk.Frame(controls);row.pack(fill='x',pady=5);ttk.Label(row,text=label,width=46).pack(side='left');ttk.Entry(row,textvariable=self.vars[k],width=12).pack(side='left')
        ttk.Checkbutton(controls,text='Pause simulation at drawdown limit (fresh marks only)',variable=self.stopvar).pack(anchor='w',pady=8)
        ttk.Button(controls,text='Start / Apply settings',command=self.start_sim,style='Accent.TButton').pack(anchor='w')
        diag=self.tab('Health'); ttk.Button(diag,text='Export structured decision audit',command=self.export_audit).pack(anchor='e'); self.health=ttk.Label(diag,text='Connecting...',justify='left',wraplength=1100); self.health.pack(anchor='w',pady=8); self.log_tree=self.tree(diag,[('time','Local time',100),('message','Event',950)],height=16,expand=True); ttk.Label(diag,text=f'Local journal: {DATA / "journal.sqlite3"}  ·  Public feeds only; no real-money execution.',style='Muted.TLabel').pack(anchor='w',pady=8)
        self.footer=ttk.Label(self,text='Connecting to public feeds…',style='Muted.TLabel'); self.footer.pack(fill='x',padx=20,pady=(0,9)); self.after(50,self.refresh)
    def tab(self,title):
        f=ttk.Frame(self.notebook,padding=12); self.notebook.add(f,text=title); return f
    def tree(self,frame,cols,height=12,expand=False):
        f=ttk.Frame(frame); f.pack(fill='both' if expand else 'x',expand=expand); names=[c[0] for c in cols]; t=ttk.Treeview(f,columns=names,show='headings',height=height); scroll=ttk.Scrollbar(f,orient='vertical',command=t.yview); scroll.pack(side='right',fill='y'); t.configure(yscrollcommand=scroll.set); h=ttk.Scrollbar(f,orient='horizontal',command=t.xview); h.pack(side='bottom',fill='x'); t.configure(xscrollcommand=h.set); t.pack(fill='both',expand=True)
        for key,title,w in cols: t.heading(key,text=title); t.column(key,width=w,minwidth=50,stretch=key in ('reason','message','slug','market','wallet'),anchor='w')
        t.tag_configure('positive',foreground=GREEN); t.tag_configure('negative',foreground=RED); t.tag_configure('muted',foreground=MUTED); return t
    def config(self):
        try:
            values={k:float(v.get()) for k,v in self.vars.items()}; assert 500<=values['paper_reentry_ms']<=10000 and .25<=values['paper_target_pct']<=8 and .25<=values['paper_min_edge_pp']<=5 and .25<=values['forward_min_pct']<=5 and 5<=values['forward_exposure_pct']<=30 and values['take_profit']>0 and values['minimum']>0 and values['min_roi']>=10 and values['min_profit']>=0 and 1<=values['wallet']<=1e9 and 0<values['risk']<=8 and 0<values['edge']<100 and 0<=values['delay']<=10000 and 0<values['drawdown']<=100
            values.update(paper_policy=self.policy_var.get(),logging_profile=self.logging_var.get(),paper_sizing=self.sizing_var.get(),paper_scale_in=self.scale_var.get(),stop=self.stopvar.get(),assets=[k for k,v in self.av.items() if v.get()],durations=[k for k,v in self.dv.items() if v.get()]); assert values['assets'] and values['durations']; return values
        except (ValueError,AssertionError): messagebox.showerror('Invalid settings','Re-entry confirmation must be 500–10000 ms. Target allocation must be 0.25–8% and minimum edge 0.25–5 pp. Forward minimum 0.25–5%, cap 5–30%. Use positive numeric values, risk up to 8% and drawdown up to 100%, edge below 100%, delay 0–10000 ms, and select at least one asset and duration.'); return None
    def start_sim(self):
        v=self.config()
        if not v: return
        if self.state.get('session') and v['wallet']!=self.state['session']['initial']:
            if messagebox.askyesno('Starting balance changed','Create a new wallet with this starting balance? The prior session will be preserved.'):
                self.e.commands.put(('new',v))
            else: v['wallet']=self.state['session']['initial']; self.vars['wallet'].set(str(v['wallet']))
        self.e.commands.put(('start',v))
    def new_sim(self):
        v=self.config()
        if v and messagebox.askyesno('Create a new paper wallet','The current session and its positions remain in the journal. Create a new paused session?'): self.e.commands.put(('new',v))
    def select_session(self,event=None):
        try: self.e.commands.put(('session',int(self.session_var.get().split(' · ')[0])))
        except ValueError: pass
    def replay_session(self):
        session=self.state.get('session')
        if not session:return
        import threading, replay53
        from queue import Queue, Empty
        q=Queue()
        def work():
            try:q.put((True,replay53.run_sqlite(DATA/'journal.sqlite3',session['id'],session['initial'])))
            except Exception as exc:q.put((False,str(exc)))
        def poll():
            try:ok,result=q.get_nowait()
            except Empty:self.after(250,poll);return
            if not ok:messagebox.showerror('Replay failed',result);return
            messagebox.showinfo('Approximate replay',result['mode']+'\nSkipped samples: '+str(result['skipped_samples'])+'\n'+'\n'.join(f"{n}: {v['entries']} entries, realized {usd(v['realized'])}, {v['open']} open, fees {usd(v['fees'])}, sampled drawdown {usd(v['approx_max_drawdown'])}" for n,v in result['strategies'].items()))
        threading.Thread(target=work,daemon=True).start();self.after(250,poll)
    def file_task(self,kind):
        if getattr(self,'io_busy',False):
            messagebox.showinfo('Export','A backup or export is already running.');return
        session=self.state.get('session')
        if not session and kind!='backup':return
        names={'backup':'prediction-lab-backup.sqlite3','trades':'prediction-lab-trades.csv','history':'prediction-lab-history.csv','audit':'prediction-lab-decision-audit.csv'}
        ext='.sqlite3' if kind=='backup' else '.csv'
        path=filedialog.asksaveasfilename(defaultextension=ext,initialfile=names[kind],filetypes=[('SQLite' if kind=='backup' else 'CSV','*'+ext)])
        if not path:return
        import threading, exports
        from queue import Queue, Empty
        q=Queue(); self.io_busy=True; sid=session['id'] if session else None
        def work():
            try:q.put((True,exports.save(DATA/'journal.sqlite3',path,kind,sid)))
            except Exception as exc:q.put((False,str(exc)))
        def poll():
            try:ok,result=q.get_nowait()
            except Empty:self.after(150,poll);return
            self.io_busy=False
            if ok:messagebox.showinfo('File saved',result)
            else:messagebox.showerror('File operation failed',result)
        threading.Thread(target=work,daemon=True).start();self.after(150,poll)
    def backup_database(self):self.file_task('backup')
    def export(self):self.file_task('trades')
    def export_history(self):self.file_task('history')
    def sync(self,tree,rows):
        old=getattr(tree,'_row_cache',{}); order=getattr(tree,'_row_order',[])
        new={str(k):(tuple(map(str,values)),tag) for k,values,tag in rows}
        wanted=list(new)
        if old==new and order==wanted:return
        for key in old.keys()-new.keys():tree.delete(key)
        for key,(values,tag) in new.items():
            if key not in old:tree.insert('', 'end',iid=key,values=values,tags=(tag,))
            elif old[key]!=(values,tag):tree.item(key,values=values,tags=(tag,))
        if order!=wanted:
            for i,key in enumerate(wanted):
                if tree.index(key)!=i:tree.move(key,'',i)
        tree._row_cache=new;tree._row_order=wanted
    def export_audit(self):self.file_task('audit')
    def market_detail(self,event=None):
        sel=self.market_tree.selection()
        if not sel:return
        m=next((m for m in self.state.get('markets',[]) if m['slug']==sel[0]),None)
        if not m:return
        self.detail.configure(text=f"{m['title']} | {m['mode']} | Fee rate: {pct(m['fee'])} | Source: {m['source']} (Coinbase spot is a proxy)")
        d=m.get('decision',{}); trace=d.get('forecast_trace',{}); lines=[f"{d.get('action','WAIT')}  ·  {m['reason']}",f"UP forecast {forecast_label(m)} ({forecast_source_label(m)})   |   Market midpoint {pct(d.get('baseline_up'))}   |   Selected side {d.get('side') or '—'}   |   Net edge {pct(d.get('edge_per_share'))}"]
        if m.get('forecast_status')!='live':lines.append('Display estimate only. Automatic entries require fresh books for both outcomes; stale quotes are never used for fills.')
        lines.append('Target: '+str(m.get('target_source','Legacy / unknown'))+' | Entry type: '+str(d.get('entry_type') or '—'))
        if trace:
            lines.append('Additive forecast adjustments (percentage points):')
            lines.append('  •  '.join(f'{k}: {v*100:+.2f}' for k,v in trace.get('contributions',{}).items()))
        allocation=d.get('allocation')
        if allocation:
            lines.append(f"Paper allocation ({allocation['mode']}): requested {usd(allocation['requested'])} | permitted {usd(allocation['budget'])} | legacy {usd(allocation['legacy_budget'])} | portfolio headroom {usd(allocation['exposure_remaining'])} | asset headroom {usd(allocation.get('asset_remaining',0))}")
            if allocation['speculative']:lines.append('Speculative reversal retains its separate small-lot limit.')
            if allocation['scale_in']:lines.append('Scale-in target is half the normal allocation.')
        if d.get('fill_check'):
            f=d['fill_check']; lines.append(f"Fill check: budget {usd(f['budget'])}; executable {f['fill']['qty']:.2f} shares; cost {usd(f['fill']['total'])} | unused budget {usd(f.get('unfilled_budget',0))}")
        for e in d.get('exit_checks',[]):
            hold=usd(e['hold_value']) if e['hold_value'] is not None else 'unknown'
            lines.append(f"Lot {e['trade_id']} {e['side']}: {e['reason']} | sale {usd(e['sale_net'])} | model hold {hold} | full liquidity {e['complete_liquidity']}")
        content='\n'.join(lines)
        if content!=getattr(self,'inspector_content',None):
            self.inspector_content=content; self.inspector.configure(state='normal'); self.inspector.delete('1.0','end'); self.inspector.insert('1.0',content); self.inspector.configure(state='disabled')
    def trade_detail(self,event=None):
        sel=self.trade_tree.selection()
        if not sel:return
        m=next((m for m in self.state.get('trades',[]) if str(m['trade_id'])==sel[0]),None)
        if m:
            d=json.loads(m['detail']); edge=d.get('expected_edge')
            self.trade_info.configure(text=f"{origin(m)} | {d.get('model','Model not recorded')} | Model edge {pct(edge)} | Fee rate {pct(d.get('fee_rate'))} | Filled at {m['avg']:.3f} | Exit: {d.get('exit',{}).get('reason','—')}")
    def review_detail(self,event=None):
        sel=self.review_tree.selection()
        if not sel:return
        t=next((r for r in self.state.get('reviews',[]) if str(r['trade_id'])==sel[0]),None)
        if t:
            original=t.get('original_entry_cost'); requested=t.get('requested_budget')
            self.review_info.configure(text=f"Lot {t['trade_id']} | Lot cost {usd(t['cost'])} | Original purchase {usd(original) if original is not None else 'Not recorded'} | Budget {usd(requested) if requested is not None else 'Not recorded'} | Entry forecast {pct(t['entry_probability'])} | Net entry edge {pct(t['entry_edge'])} | Holding time {round(t['holding_s']) if t['holding_s'] is not None else 'unknown'} sec | Partial close: {t['partial']} | {t['exit_reason']}")
    def render_learning(self,s):
        def metric(v):return '—' if v is None else f'{v:.4f}'
        def money(v):return 'Pending' if v is None else usd(v)
        self.sync(self.validation_tree,[(r['minutes'],(DURATIONS[r['minutes']],r['unique'],r['train'],r['test'],pct(r['weight']),metric(r['candidate_brier']),metric(r['current_brier']),metric(r['market_brier']),r['status']),'positive' if r['status']=='Shadow candidate only' else 'muted') for r in s.get('validation',[])])
        self.sync(self.review_tree,[(r['trade_id'],(r['market'],r['side'],r['entry_actor']+' / '+r['exit_actor'],f"{r['entry']:.3f}",usd(r['cost']),usd(r['pnl']),pct(r['roi']),money(r['hold_pnl']),money(r['exit_vs_hold']),'Pending' if r['correct'] is None else 'Correct' if r['correct'] else 'Wrong',r['exit_reason']),'positive' if r['pnl']>0 else 'negative') for r in s.get('reviews',[])])
        rows=s.get('reviews',[])
        def summary(actor):
            entries=[r for r in rows if r['entry_actor']==actor]
            known=[r for r in entries if r['correct'] is not None]
            exits=[r for r in rows if r['exit_actor']==actor.lower() and r['exit_vs_hold'] is not None]
            accuracy=pct(sum(r['correct'] for r in known)/len(known)) if known else '—'
            delta=usd(sum(r['exit_vs_hold'] for r in exits)/len(exits)) if exits else '—'
            return f"{actor}: {len(entries)} closed lots · direction accuracy {accuracy} ({len(known)} resolved) · mean exit vs hold {delta} ({len(exits)} resolved sales)"
        self.review_summary.configure(text=summary('Bot')+'\n'+summary('Manual'))
        self.review_detail()
    def set_widget(self,widget,**options):
        old=getattr(widget,'_lab_options',{})
        changed={key:value for key,value in options.items() if old.get(key)!=value}
        if changed:
            widget.configure(**changed);widget._lab_options={**old,**changed}
    def refresh(self):
        try: self.render()
        except Exception as exc: self.footer.configure(text=f'Display warning: {exc}')
        if not getattr(self,'closing',False): self.after(50,self.refresh)
    def render(self):
        s=self.e.state
        if not s:return
        if 'fatal' in s:self.footer.configure(text='Engine error: '+s['fatal']);return
        selected=self.notebook.select()
        if s is self.state and selected==getattr(self,'rendered_tab',None):return
        self.rendered_tab=selected
        self.state=s; session=s['session']; cfg=s['config'];
        visible=lambda widget:widget.winfo_ismapped()
        if self.loaded_session!=session['id']:
            self.loaded_session=session['id']; self.vars['wallet'].set(str(session['initial']))
            for k in ('risk','drawdown','edge','delay','minimum','min_roi','min_profit','take_profit','paper_target_pct','paper_min_edge_pp','paper_reentry_ms','forward_min_pct','forward_exposure_pct'):self.vars[k].set(str(cfg.get(k,DEFAULT[k])))
            self.policy_var.set(cfg.get('paper_policy',DEFAULT['paper_policy'])); self.logging_var.set(cfg.get('logging_profile',DEFAULT['logging_profile'])); self.sizing_var.set(cfg.get('paper_sizing',DEFAULT['paper_sizing'])); self.scale_var.set(cfg.get('paper_scale_in',False))
            self.stopvar.set(cfg['stop']);
            for a,v in self.av.items():v.set(a in cfg['assets'])
            for n,v in self.dv.items():v.set(n in cfg['durations'])
            self.session_var.set(f"{session['id']} · {usd(session['initial'])}")
        self.set_widget(self.combo,values=[f"{a['id']} · {usd(a['initial'])}" for a in s['sessions']]); self.set_widget(self.run_label,text='● PAPER BOT RUNNING' if s['running'] else '● PAPER BOT PAUSED',foreground=GREEN if s['running'] else BLUE)
        self.set_widget(self.metrics['equity'],text=usd(s['equity'])+('*' if s['estimated'] else '')); self.set_widget(self.metrics['cash'],text=usd(session['cash'])); self.set_widget(self.metrics['pnl'],text=usd(s['pnl']),foreground=GREEN if s['pnl']>=0 else RED);
        if visible(self.research_tree):
            self.sync(self.research_tree,[(r[0],(r[0],r[1],r[2],r[3] or 0,usd(r[4]),usd(r[5]), *self.research_metrics(s,r[0])), 'positive' if r[4]>0 else 'negative' if r[4]<0 else '') for r in s.get('research',[])])
        self.set_widget(self.execution_health,text=s['status'].get('Official targets','Waiting for targets')+'   |   '+s['status'].get('Prediction coverage','Waiting for feeds'))
        if visible(self.breakdown_tree) and (s.get('stats_at'),session['id'])!=getattr(self,'decisions_rendered',None):
            self.decisions_rendered=(s.get('stats_at'),session['id'])
            u=s.get('usage',{}); median=u.get('median')
            self.set_widget(self.usage_label,text=f"Original purchases: {u.get('buys',0)}  |  Cumulative cost: {usd(u.get('turnover',0))}  |  Median purchase: {usd(median) if median is not None else '—'}")
            self.sync(self.breakdown_tree,[(i,(r['group'],r['name'],r['n'],pct(r['wins']/r['n']),usd(r['cost']),usd(r['pnl']),pct(r['roi']),f"{r['pf']:.2f}" if r['pf'] is not None else '—'),'positive' if r['pnl']>0 else 'negative') for i,r in enumerate(s.get('strategy_breakdown',[]))])
            self.sync(self.opportunity_tree,[(i,(r['reason'],r['markets'],r['positive_edge'],r['resolved'],pct(r['correct']/r['resolved']) if r['resolved'] else '—'),'') for i,r in enumerate(s.get('opportunities',[]))])
        self.render_overview(s)
        if visible(self.review_tree) and (s.get('stats_at'),session['id'])!=getattr(self,'learning_rendered',None):
            self.learning_rendered=(s.get('stats_at'),session['id']); self.render_learning(s)
        if self.overview_chart.winfo_ismapped(): self.draw_chart(s['equity_history'],self.overview_chart)
        if self.visual.winfo_ismapped(): self.draw_visual(s)
        def price(v):return '—' if v is None else f'{v:,.4f}'
        if visible(self.market_tree):
            self.sync(self.market_tree,[(m['slug'],(m['asset'],DURATIONS[m['minutes']],countdown(m['remaining']),price(m['spot']),price(m['target']),price(m['up']),price(m['down']),forecast_label(m),forecast_source_label(m),('—' if m['edge'] is None else f"{100*m['edge']:+.1f} pp"),('—' if m['age'] is None else f"{m['age']:.2f}s"),m['reason']),'positive' if m['reason']=='Paper position opened' else 'muted' if m.get('forecast_status')!='live' else '') for m in s['markets']]); self.market_detail()
        if visible(self.trade_tree) and s['trades'] is not getattr(self,'journal_rendered_trades',None):
            self.journal_rendered_trades=s['trades']
            self.sync(self.trade_tree,[(str(t['trade_id']),(fmt_time(t['at']),t['asset'],DURATIONS[t['minutes']],t['side']+' · '+origin(t),f"{t['quote']:.3f}",f"{t['avg']:.3f}",f"{t['qty']:.2f}",usd(t['cost']+t['fee']),usd(t['fee']),pct(t['prob']),t['outcome'] or 'OPEN / pending','—' if t['pnl'] is None else usd(t['pnl']),'—' if t['pnl'] is None or not t['cost']+t['fee'] else f"{100*t['pnl']/(t['cost']+t['fee']):.2f}%",t['slug']),'muted' if t['pnl'] is None else 'positive' if t['pnl']>=0 else 'negative') for t in s['trades']]);
        if visible(self.perf):
            self.sync(self.perf,[(i,(x['label'],x['n'],pct(x['wins']/x['n']) if x['n'] else '—',usd(x['pnl']),usd(x['fees'])),'positive' if x['pnl']>0 else 'negative' if x['pnl']<0 else '') for i,x in enumerate(s['perf'])]); self.sync(self.cal,[(i,(x['range'],x['n'],pct(x['forecast']),pct(x['actual'])),'') for i,x in enumerate(s['calibration'])]); b=s['brier']; base=s['baseline_brier']; self.stat_summary.configure(text='Updating historical analytics…' if s.get('stats_at') is None else f"Resolved forecasts: {s['pred_n']}   |   Brier: {b:.4f}   |   Market baseline: {base:.4f}   |   Total fees: {usd(s['fees'])}" if b is not None else f"Awaiting resolved forecasts · Fees paid: {usd(s['fees'])}")
        if visible(self.tape):
            self.sync(self.tape,[(i,(fmt_time(x['at']),x['asset'],DURATIONS[x['minutes']],x['outcome'],x['side'],x['price'],x['size']),'positive' if x['side']=='BUY' else 'negative') for i,x in enumerate(s.get('tape',[]))])
        if visible(self.leader):
            self.trader_status.configure(text=s['status'].get('Leaderboard','Waiting')+'  /  '+s['status'].get('Trader activity','Waiting')); self.sync(self.leader,[(i,(x.get('rank'),x.get('user_name') or 'Anonymous',usd(float(x.get('pnl') or 0)),usd(float(x.get('volume') or 0)),x.get('user_id','')),'') for i,x in enumerate(s['leaders'])]); self.sync(self.activity,[(i,(str(x.get('timestamp','')),x.get('user_name') or x.get('user_id',''),x.get('side',''),x.get('outcome',''),x.get('price',''),x.get('size',''),x.get('condition_id','')),'') for i,x in enumerate(s['activity'][:100])])
        if visible(self.ranking_tree):
            self.set_widget(self.ranking_label,text=s['status'].get('Ranked opportunities','Waiting for candidates')+'  |  '+s['status'].get('Degraded feed time',''))
            views=sorted(s['markets'],key=lambda m:(m.get('opportunity_rank',999),-m.get('opportunity_score',0),m['slug']))
            self.sync(self.ranking_tree,[(m['slug'],(m['asset']+' '+DURATIONS[m['minutes']],m.get('opportunity_rank','—'),f"{m['opportunity_score']:.4f}" if 'opportunity_score' in m else '—',pct(m.get('conservative_probability')),usd((m.get('allocation') or {}).get('budget',0)), (m.get('memory') or {}).get('purchases','—'),usd((m.get('memory') or {}).get('realized',0)),m['reason'],f"{m.get('forecast_status','—')} / {m.get('feed_health',{}).get('state_age',0):.1f}s"),'positive' if m.get('action')=='BUY' else '') for m in views])
            def brier(x):return f"{x:.4f}" if x is not None else '—'
            self.sync(self.profile_tree,[(r['asset']+str(r['minutes']),(r['asset']+' '+DURATIONS[r['minutes']],r['n'],r['fit'],r['holdout'],pct(r['weight']),brier(r['candidate']),brier(r['model']),brier(r['market']),r['status']),'') for r in s.get('profiles',[])])
        if visible(self.forward_tree):
            def price(v):return f'{v:.3f}' if v is not None else '—'
            self.set_widget(self.forward_risk,text=s['status'].get('Forward utilization','Forward strategy inactive'))
            rows=[]
            for m in s['markets']:
                for side,plan in (m.get('forward_plans') or {}).items():
                    if not plan:continue
                    rows.append((m['slug']+side,(m['asset']+' '+DURATIONS[m['minutes']],side,f"{plan['horizon_s']:.0f}",price(plan['entry_cost_per_share']),price(plan['expected_future_net']),pct(plan['settlement_probability']),price(plan['low_bid']),price(plan['high_bid']),price(plan['targets'][1]['price']) if len(plan['targets'])>1 else '—',pct(plan['targets'][1]['probability_at_horizon']) if len(plan['targets'])>1 else '—',f"{plan['edge']*100:+.2f} pp",usd((m.get('allocation') or {}).get('budget',0)) if side==m.get('side') else '—',m['reason'] if side==m.get('side') else 'Alternative side'),'positive' if side==m.get('side') and m.get('action')=='BUY' else ''))
            self.sync(self.forward_tree,rows)
        if visible(self.path_tree):
            rows=[]
            def seconds(n):return f'{n:.0f}' if n is not None else '—'
            for m in s['markets']:
                for side,entry in (m.get('path_estimates') or {}).items():
                    for source,data in (('Scenario',entry.get('scenario')),('Historical',entry.get('historical'))):
                        if not data:continue
                        targets=data['targets'];label='Scenario / unvalidated' if source=='Scenario' else data['source']+' / '+data['status']+f" ({data['phase']}%, n={data['phase_windows']})"
                        rows.append((m['slug']+side+source,(m['asset']+' '+DURATIONS[m['minutes']],side,label,f"{entry['reference_bid']:.3f}",seconds(data['horizon_s']),*(pct(x['probability']) for x in targets),pct(data['down5']),seconds(targets[1]['median_hit_s']),f"{entry['reference_bid']+data['median_low_delta']:.3f} / {entry['reference_bid']+data['median_peak_delta']:.3f}",f"{entry['break_even_bid']:.3f} · {entry['break_even_basis']}" if entry['break_even_bid'] is not None else '—',pct(data.get('recovery_probability'))),'muted' if source=='Scenario' else ''))
            self.sync(self.path_tree,rows)
            def scores(r,i):return f"{r['candidate'][i]:.4f} / {r['baseline'][i]:.4f}" if r.get('candidate') is not None and r.get('baseline') is not None else '—'
            self.sync(self.path_validation,[(r['asset']+str(r['minutes']),(r['asset']+' '+DURATIONS[r['minutes']],r['unique'],r['fit'],r['holdout'],r['censored'],scores(r,1),scores(r,4),f"{r['scenario'][1]:.4f} ({r['scenario_markets']})" if r.get('scenario') else '—',r['assessment']),'') for r in s.get('path_summary',[])])
        if visible(self.log_tree):
            self.health.configure(text='\n'.join(f'{k}: {v}' for k,v in s['status'].items())+'\nOfficial Chainlink TWAP: private authenticated stream; not connected.\nAll fills are local, non-executing simulations.'); self.sync(self.log_tree,[(i,(fmt_time(t),msg),'') for i,(t,msg) in enumerate(s['logs'])])
        self.footer.configure(text=f"{s['status'].get('Discovery','Discovering markets')}  |  Last book message: {time.time()-s['lastws']:.1f}s ago  |  {'* Equity includes cost-basis marks for stale/expired open positions' if s['estimated'] else 'Equity marked to live bid; excludes hypothetical liquidation fees'}  |  Paper allocation · Lab 5.5") if s['lastws'] else self.footer.configure(text='Waiting for first Polymarket order-book snapshot…'); self.draw_chart(s['equity_history']) if self.chart.winfo_ismapped() else None
    def research_metrics(self,s,name):
        d=s.get('research_diagnostics',{}).get(name,{})
        return tuple('—' if d.get(k) is None else fmt(d[k]) for k,fmt in [('profit_factor',lambda v:f'{v:.2f}'),('roi',pct),('hold',lambda v:f'{v:.0f}'),('missed',usd)])
    def render_overview(self,s):
        now=time.time(); trades=s['trades']; opened=[t for t in trades if t['outcome'] is None]; marks=s.get('marks',{})
        unrealized=s['equity']-s['session']['cash']-s['exposure']; payout=sum(max(sum(t['qty'] for t in opened if t['slug']==slug and t['side']==side) for side in ('UP','DOWN')) for slug in {t['slug'] for t in opened}); gain=payout-s['exposure']
        self.set_widget(self.metrics['deployed'],text=usd(s['exposure']))
        self.set_widget(self.metric_labels['deployed'],text='DEPLOYED COST · '+pct(s['exposure']/s['equity']) if s['equity']>0 else 'DEPLOYED COST')
        self.set_widget(self.metrics['unrealized'],text=usd(unrealized)+('*' if s['estimated'] else ''),foreground=GREEN if unrealized>=0 else RED)
        self.set_widget(self.metrics['payout'],text=usd(payout)); self.set_widget(self.metrics['potential'],text=usd(gain))
        if self.positions.winfo_ismapped():
            priority={'Checking delayed fill':0,'Edge below threshold':1,'Wide spread':2,'Outside research entry window':3}
            candidates=sorted(s['markets'],key=lambda m:(priority.get(m['reason'],4),-(m['edge'] if m['edge'] is not None else -1)))
            rows=[]
            for m in candidates:
                side=m.get('side'); edge=m['edge']; reason=m['reason']; threshold=m.get('threshold',s['config']['edge']/100)
                if reason=='Edge below threshold': reason+=f" · needs {100*(threshold-edge):.1f} pp more"
                elif reason=='Checking delayed fill': reason='READY · validating fill and liquidity'
                elif reason=='Wide spread': reason+=f" · {m['spread']:.3f}, max 0.035"
                elif reason=='Too close to expiration': reason+=' · insufficient time for confirmation'
                ask=m.get(side.lower()) if side else None
                rows.append((m['slug'],(m['asset']+' '+DURATIONS[m['minutes']],side or '—',countdown(m['remaining']),f'{ask:.3f}' if ask is not None else '—',pct(m.get('candidate_prob')),f'{100*edge:+.1f} / {100*threshold:.1f} pp' if edge is not None else '—',usd(m['allocation']['budget']) if 'allocation' in m else '—',reason),'positive' if m['reason']=='Checking delayed fill' else 'muted' if m['reason'] in ('Disabled','Already traded','Paused') else ''))
            self.sync(self.candidates,rows)
            rows=[]
            by_slug={m['slug']:m for m in s['markets']}
            for t in opened:
                bid=marks.get(t['trade_id']); cost=t['cost']+t['fee']; pnl=t['qty']*bid-cost if bid is not None else None
                rows.append((str(t['trade_id']),(t['asset']+' '+DURATIONS[t['minutes']],t['side']+' · '+origin(t),countdown(t['end']-now) if t['end']>now else 'Awaiting result',usd(cost),f"{t['avg']:.3f}",f'{bid:.3f}' if bid is not None else 'No fresh bid',forecast_label(by_slug.get(t['slug'],{}),t['side'],now),usd(pnl) if pnl is not None else '—',usd(t['qty']),usd(t['qty']-cost)),'muted' if pnl is None else 'positive' if pnl>=0 else 'negative'))
            self.sync(self.positions,rows)
            self.sync(self.events,[(str(t['trade_id']),(fmt_time(t['at']),t['asset']+' '+DURATIONS[t['minutes']],t['side'],'Bought / open' if t['outcome'] is None else 'Sold early' if t['outcome']=='SOLD' else 'Settled · '+('won' if t['side']==t['outcome'] else 'lost'),usd(t['cost']+t['fee']),usd(t['pnl']) if t['pnl'] is not None else '—'),'muted' if t['pnl'] is None else 'positive' if t['pnl']>=0 else 'negative') for t in trades[:50]])
        current={t['trade_id']:t['outcome'] for t in trades}
        if trades is not getattr(self,'activity_trades',None) or now-getattr(self,'activity_at',0)>=1:
            self.activity_trades=trades;self.activity_at=now
            events=[]
            for t in trades:
                name=t['asset']+' '+DURATIONS[t['minutes']]+' '+t['side']; key=t['trade_id']; detail=json.loads(t['detail'])
                events.append((t['at'],f"BUY {origin(t)} · {name} · {usd(t['cost']+t['fee'])}",GREEN))
                if t['end']<=now and (t['outcome']!='SOLD' or detail.get('exit',{}).get('at',0)>=t['end']):
                    events.append((t['end'],f"EXPIRED · {name} · {'awaiting official result' if t['outcome'] is None else 'market ended'}",BLUE))
                if t['outcome'] is not None:
                    close=detail.get('exit' if t['outcome']=='SOLD' else 'settlement',{}).get('at')
                    msg=f"{'SELL' if t['outcome']=='SOLD' else 'SETTLED '+('WIN' if t['side']==t['outcome'] else 'LOSS')} · {name} · P/L {usd(t['pnl'])}"
                    events.append((close,msg,GREEN if t['pnl']>=0 else RED))
            events.sort(key=lambda x:x[0] or 0,reverse=True)
            lines=[(f"{fmt_time(at) if at is not None else 'Time unknown'}  |  {msg}",color) for at,msg,color in events[:100]]
            if lines!=self.event_cache:
                self.activity_list.delete(0,'end')
                for i,(line,color) in enumerate(lines): self.activity_list.insert('end',line); self.activity_list.itemconfig(i,fg=color)
                self.event_cache=lines
        if self.notice_session!=s['session']['id']:
            self.notice_session=s['session']['id']; self.notice_queue=[]; self.notice_until=0; self.last_marks={}; self.activity_strip.configure(text='Session loaded · recent activity below',foreground=BLUE)
        elif current!=self.seen:
            for t in reversed(trades):
                name=t['asset']+' '+DURATIONS[t['minutes']]+' '+t['side']; key=t['trade_id']
                if key not in self.seen: self.notice_queue.append((f"BOUGHT · {name} · {usd(t['cost']+t['fee'])}",GREEN))
                if t['outcome'] is not None and self.seen.get(key) is None: self.notice_queue.append((f"{'SOLD' if t['outcome']=='SOLD' else 'SETTLED'} · {name} · P/L {usd(t['pnl'])}",GREEN if t['pnl']>=0 else RED))
        self.seen=current
        if now>=self.notice_until and self.notice_queue:
            msg,color=self.notice_queue.pop(0); self.notice.configure(text=msg,foreground=color); self.activity_strip.configure(text=msg,foreground=color); self.notice_until=now+2
        elif now>=self.notice_until: self.notice.configure(text='Paper trading only · no real orders',foreground=MUTED)

    def sell_selected(self,fraction):
        selected=self.positions.selection()
        if not selected:return
        t=next((t for t in self.state.get('trades',[]) if str(t['trade_id'])==selected[0] and t['outcome'] is None),None)
        if t:self.e.commands.put(('manual_sell',(self.state['session']['id'],t['slug'],t['trade_id'],fraction)))

    def manual_buy_dialog(self,m,side,sid):
        self.e.commands.put(('manual_buy',(sid,m['slug'],side,None)))
        self.notice.configure(text=f"BUY REQUEST · {m['asset']} {side}",foreground=BLUE)
        self.notice_until=time.time()+2
    def draw_visual(self,s):
        c=self.retained_visual; c.begin(); w=max(600,c.winfo_width()); h=max(360,c.winfo_height()); cols=3; cw=(w-24)/cols; ch=max(310,(h-48)/4); c.configure(scrollregion=(0,0,w,44+4*ch))
        c.create_text(12,12,anchor='nw',text='Market watch  /  UP vs DOWN',fill=FG,font=('Segoe UI',14,'bold'))
        c.create_text(w-12,15,anchor='ne',text=self.notice.cget('text'),fill=BLUE,font=('Segoe UI',10,'bold'))
        positions={t['slug']:t for t in s['trades'] if t['outcome'] is None}; traded={t['slug']:t for t in reversed(s['trades'])}
        self.last_marks={k:v for k,v in self.last_marks.items() if k in positions or (isinstance(k,tuple) and k[0] in positions)}
        
        for i,(asset,minutes) in enumerate((a,n) for a in ASSETS for n in DURATIONS):
            c.group(i)
            m=next((v for v in s['markets'] if v['asset']==asset and v['minutes']==minutes),None)
            if m is None:
                x=12+(i%cols)*cw; y=44+(i//cols)*ch
                c.create_rectangle(x,y,x+cw-9,y+ch-7,fill=PANEL,outline=BORDER)
                c.create_text(x+10,y+9,anchor='nw',text=asset+'  '+DURATIONS[minutes],fill=FG,font=('Segoe UI',12,'bold'))
                c.create_text(x+10,y+40,anchor='nw',text='Waiting for next prediction…',fill=MUTED)
                continue
            x=12+(i%cols)*cw; y=44+(i//cols)*ch; r=x+cw-9; b=y+ch-7
            c.create_rectangle(x,y,r,b,fill=PANEL,outline=BORDER)
            c.create_text(x+10,y+9,anchor='nw',text=m['asset']+'  '+DURATIONS[m['minutes']],fill=FG,font=('Segoe UI',12,'bold'))
            c.create_text(r-10,y+10,anchor='ne',text=countdown(m['remaining']),fill=BLUE,font=('Segoe UI',11,'bold'))
            display=m
            p=m.get('display_prob'); stale=m.get('forecast_status')=='last_known'
            choices=m.get('choices',{}) if m.get('forecast_status')=='live' else {}
            a=x+10; z=r-10; yy=y+43
            label=forecast_source_label(m)
            c.create_text(a,y+27,anchor='nw',text=label,fill=BLUE if m.get('forecast_status')=='live' else '#e8b76c',font=('Segoe UI',8,'bold'))
            if p is None:
                c.create_rectangle(a,yy,z,yy+12,fill=BORDER,outline=''); c.create_text((a+z)/2,yy+23,text='Awaiting reliable inputs',fill=MUTED,font=('Segoe UI',8))
            if p is not None:
                c.create_rectangle(a,yy,z,yy+12,fill='#80535a' if stale else RED,outline=''); c.create_rectangle(a,yy,a+(z-a)*p,yy+12,fill='#397c68' if stale else GREEN,outline='')
                for side,anchor,xx,color in [('UP','nw',a,GREEN),('DOWN','ne',z,RED)]:
                    q=choices.get(side,{}); roi=q.get('roi'); prob=p if side=='UP' else 1-p
                    c.create_text(xx,yy+12,anchor=anchor,text=f'{side} {prob:.1%}'+(f'  EV {roi:+.1%}' if roi is not None else ''),fill=color,font=('Segoe UI',10,'bold'))
            history=display.get('history',[]);
            if len(history)>1 and ch>=300:
                xy=[]; t0=history[0][0]; t1=history[-1][0]
                for ts,v in history: xy.extend((a+(z-a)*(ts-t0)/max(1,t1-t0),yy+95-20*v))
                c.create_line(*xy,fill=MUTED if stale else BLUE,width=2)
            f=display.get('flow',{}); largest=f.get('largest',[]);
            if p is not None and f.get('count') and ch>=110:
                c.create_text(a,yy+34,anchor='nw',text=f"Flow {f['pressure']:+.0%} · {f['count']} trades · Largest ${largest[0]['usd']:,.0f} {largest[0]['side']} {largest[0]['outcome']}",fill=BLUE,font=('Segoe UI',8),width=max(80,z-a))
            lots=[t for t in s['trades'] if t['slug']==m['slug'] and t['outcome'] is None]
            top=b-150
            c.create_rectangle(a,top,z,b-7,fill='#111d29',outline=BORDER)
            for j,side in enumerate(('UP','DOWN')):
                group=[t for t in lots if t['side']==side]; cost=sum(t['cost']+t['fee'] for t in group)
                vals=[(t,s['marks'].get(t['trade_id'])) for t in group]; net=sum(t['qty']*bid for t,bid in vals if bid is not None)
                pnl=net-cost if group and all(bid is not None for t,bid in vals) else None
                c.create_text(a+8,top+8+j*28,anchor='nw',text=f"{side} · {len(group)} lots · {usd(cost)} · P/L {usd(pnl) if pnl is not None else '—'}",fill=GREEN if side=='UP' else RED,font=('Segoe UI',10,'bold'))
                l=a+8+j*(z-a-16)/2; rr=l+(z-a-16)/2-3; tag=f'buy_{i}_{side}'
                c.create_rectangle(l,b-34,rr,b-12,fill='#245846' if side=='UP' else '#653943',outline='',tags=(tag,))
                c.create_text((l+rr)/2,b-23,text='Buy '+side,fill=FG,font=('Segoe UI',10,'bold'),tags=(tag,))
                c.tag_bind(tag,'<Button-1>',lambda e,m=m,side=side,sid=s['session']['id']:self.manual_buy_dialog(m,side,sid))
            c.create_text(a+8,top+66,anchor='nw',text=m['reason'],fill=MUTED,font=('Segoe UI',9),width=max(80,z-a-16))
        c.end()
    def draw_chart(self,points,canvas=None):
        c=canvas if canvas is not None else self.chart; w=max(c.winfo_width(),200); h=max(c.winfo_height(),90)
        key=(id(points),w,h)
        if getattr(c,'chart_key',None)==key and getattr(c,'chart_points',None) is points:return
        c.chart_key=key;c.chart_points=points;c.delete('all')
        if len(points)<2: c.create_text(w/2,h/2,text='Collecting paper equity history…',fill=MUTED);return
        vals=[p['value'] for p in points]; lo=min(vals); hi=max(vals); span=max(hi-lo,.01); lo-=span*.1;hi+=span*.1; x0=80;y0=12; x1=w-18;y1=h-26
        for k in range(4):
            y=y0+(y1-y0)*k/3; c.create_line(x0,y,x1,y,fill=BORDER);c.create_text(x0-7,y,text=usd(hi-(hi-lo)*k/3),anchor='e',fill=MUTED,font=('Segoe UI',9))
        t0=points[0]['at'];t1=points[-1]['at']; xy=[]
        for p in points:xy.extend((x0+(x1-x0)*(p['at']-t0)/max(1,t1-t0),y1-(y1-y0)*(p['value']-lo)/(hi-lo)))
        c.create_line(*xy,fill=GREEN,width=2);c.create_text(x0,h-10,text=fmt_time(t0),anchor='w',fill=MUTED);c.create_text(x1,h-10,text=fmt_time(t1),anchor='e',fill=MUTED)
    def close(self):
        if getattr(self,'closing',False):return
        if getattr(self,'io_busy',False):
            messagebox.showinfo('File operation running','Wait for the backup or export to finish before closing.');return
        self.closing=True; self.e.commands.put(('quit',None)); self.footer.configure(text='Closing journal and flushing decision audit…')
        def wait():
            if getattr(self.e,'thread',None) and self.e.thread.is_alive(): self.after(100,wait)
            else:
                if not getattr(self.e,'audit_shutdown_ok',True): messagebox.showwarning('Audit shutdown','Some supplemental decision rows may not have been saved. Financial ledger commits are independent.')
                self.destroy()
        wait()

if __name__=='__main__': App().mainloop()
