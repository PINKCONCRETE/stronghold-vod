// Local review only. The original intent, flag list and evidence remain visible.
tracker=(()=>{
 const names={
  token_transfer:"召唤物名称、按下位置、前后费用牌和在场召唤者一致",
  token_still:"面板出现，未见稳定格位变化",token_view:"面板前后缺少连续可见的格位",
  token_press:"未定位按下位置",token_arrival:"缺少唯一且稳定的空格落点",
  token_conflict:"队列或其他格位变化与移动冲突",token_owner:"未核到对应的在场召唤者",
  transfer:"起点消失，落点同费",reciprocal:"两格费用对调",reciprocal_extra:"两格费用对调，另有格位变化",
  appearance_swap:"同费，核对前后外观",pose_swap:"同费，小人姿态互换",other_changes:"起落点相符，另有格位变化",
  detail_swap:"详情名、方向圈和两格变化共同确认互换",
  hand_landing:"备战区与场上两格连续变化，方向圈确认互换",
  bench_drop:"按下位置、宽视角松手和落位画面一致",
  visible_path:"前后看到了同名小人",delayed_peer:"稍后仍能看到另一张同名卡",source_refilled:"起点被其他单位占用",
  displaced:"被换下的干员回到备战区",original:"局部帧不足，沿用原移动候选",turned:"原格朝向改变",
  hand_pair:"只确定两张手牌互换，拖动方向未知",aim_conflict:"方向框和格位冲突",unchanged:"未见落点变化",
  same_position:"仍在原格，可能是取消或重复选向",ambiguous_origin:"无法唯一确定起点",
  held:"原卡仍在原格，未见落点生效",reselected:"重复选向，未见方向变化",pointed_transfer:"已核对起点指针和新格位",
  pointer_conflict:"指针位置和推测的起点不一致",
  missing_destination:"未确定落点",missing_name:"名字未读清",missing_view:"前后画面不足",
  incomplete_transition:"格位变化不完整",path_conflict:"费用或路径不符",peer_conflict:"交换对象不符",
  name_conflict:"前后名字冲突",unconfirmed_swap:"换位证据不足",concurrent:"同时多处变化",
  tier_conflict:"费用与名单不符",shelf_gain:"物品栏新增一格",hand_gain:"备战区新增一格",
  gear_merge:"同名装备从干员身上取下，和奖励合成后回到物品栏",
  covered_plaque:"遮挡复核后，起点和落点变化一致",
  unlocated:"暂未定位新卡",receipt_conflict:"取得记录与槽位不符",sale:"出售框和原始出售记录",
  sale_and_loss:"出售框出现，原格随后消失",unconfirmed_sale:"出售尚未确认",seller_conflict:"出售对象有冲突",
  shelf_move:"物品栏位置改变",shelf_swap:"物品栏互换",shelf_conflict:"物品格前后不符",
  equipped:"目标装备格增加",consumed:"使用消耗品",unverified_item:"拖动物品，效果待核",
  rack_steady:"拖起后图案未变，未见装备格增加",
  item_continuation:"连续拖动中，尚未松手",bench_before_item:"物品遮挡前后落点相符",
  shield_contact:"移入盾牌所在格",
  shield_cross:"干员与盾牌互换位置，前后分别核对同帧小人和盾徽",
  shield_hand:"干员移入盾牌格，盾牌回到备战区",
  shield_grant:"涤火杰西卡上场，原手牌格出现盾牌",
  shield_swap:"与涤火杰西卡换位，她的盾牌同时回到备战区",
  settled_swap:"费用未变，等落地特效消退后复查双方小人",
  paired_swap:"与本回合的部署面板相同，两格小人互换且落地方向相符",
  sale_on_receipt:"新卡短暂停留，核对到手、出售框、指针、加一金和原格恢复",
  name_from_pair:"部署前手牌和再次拖动前的小人均支持同一名字",
  returned_shield:"落点小人与新增手牌格的盾牌同时匹配",
  overflow_move:"十格已满，落点小人出现且画面新增无法放置提示",
  sale_hand_loss:"出售框、单笔收入、备战区唯一消失的卡和原姓名一致",
  sale_popup_loss:"指针停留、弹窗小人、单笔加一金和唯一消失的手牌一致",
  sale_retained:"弹窗前余额已经增加，前后同一张卡仍在原格，不计出售",
  sale_shield:"原格费用没变，出售后已换成盾牌",
  sale_held:"长按遮住了售前手牌。逐一核对售后其余九张卡",
  sale_edge:"出售对象与收入吻合，左侧首格的费用牌短时受遮挡",
  sale_overlap:"售出后两张同名卡消失，原格读到同名补位。合成另核",
  shield_recall:"干员换格，盾牌回到备战区，延后复查落地费用牌",
  item_effect:"使用效果不明",target_conflict:"使用目标冲突",merge:"达到合成份数，等待核对落点",
  sale_final_panel:"以最后连续选中的干员核对",sale_refilled:"出售后原格立即补位",sale_group:"连续出售，分别核对卡片",
  sale_isolated:"出售前后只少了一名干员",observed_loss:"仅见原卡离开，出售未确认",
  copy_gap:"未集齐所需的实例",cause_conflict:"合成原因不确定",late_receipt:"购买凭据较晚，当前帧先不合成",
  title_swap:"面板名字、按下位置和两格小人变化一致",template_swap:"同费换位，双方头部模板在对方格位匹配",
  directed_swap:"跨行同费互换，按下格、落地箭头及小人跨格匹配一致",
  pointed_landing:"原格消失、落点箭头与按下位置吻合，其他被挡格可由队列解释",
  pointed_swap:"按下位置和双向小人模板证明同费互换，姓名取自队列",
  hand_exchange:"同费用备战干员与场上干员互换，已复查两格外观及方向",
  hand_refilled:"干员上场后备战原格自动补位，不沿用旧干员身份",
  already_merged:"已随此前的自动合成结算，未再新增卡片",
  sale_sequence:"连续出售，逐张比对弹窗和整组离场格",sale_after_gain:"刚取得的卡片随即离场",
  sale_by_cursor:"同格指针、同名卡离场与收入吻合，未读到出售框",sale_before_roll:"短暂出售框，到账后随即刷新",
  delayed_merge:"购买凭据补齐，在此处结算",pose:"合成后小人",drag_name:"后续拖动读名",
  surviving_slot:"原格持续留人，推测落点",delayed_receipt:"延迟购买凭据",reward_plaques:"奖励面板后方连续四帧保留原格",
  temporal_pose:"跨帧动效和小人名字同时吻合"
 };
 const hints={direction_conflict:"朝向有冲突",name_from_pose:"小人补名",name_from_queue:"队列补名",name_from_glyph:"单字模板",
  name_from_detail:"详情字形补名",exchange_back:"相邻两次换回",
  two_slot_check:"逐帧检查备战区和场上两格",
  item_detail_check:"复查物品名和使用效果",
  name_from_shop:"多帧卡面补名",
  token_multiple:"在场有多个可能的召唤者，不指定归属",token_occlusion:"其他遮挡格由已有队列解释",
  token_exchange:"召唤物与备战干员交换，保留原干员装备",token_refill:"原格随即补入不同阶数的卡",
  delayed_equipment:"普通博士投影占一格，下一回合移除。精锐结果另核",
  golden_reward:"装备合成，无额外点击",
  plaque_recheck:"用同格多帧小人复核阶数牌",
  direction_recheck:"按松手时的方向环、指针或落地箭头复核",
  custom_tier:"自选干员按本局实例和前后阶数核对",
  golden_projection:"金色博士投影已消耗，原装备条未增加，精锐结果另核",
  name_from_panel:"详情框模板补名",panel_agrees:"详情模板复核一致",panel_conflict:"详情模板冲突",
  title_expanded:"单帧只读到末字，采用完整标题、小人和队列一致的名字",
  high_ground_target:"高台落点复查",dense_target:"末帧落点复查",
  equipment_replacement:"替换后装备格已复查",
  same_tier_refill:"同费立即补位",vacancy_from_hover:"空槽提示与新增条",same_target_sprite:"前后小人一致",
  pager_refill:"寻呼模块使用后同阶补位，另外四个图标稳定",
  coupon_receipt:"购入后从同一格拖起，消耗后出现物品三选一",
  neighbor_recheck:"相邻格闪烁复查",hover_only:"仅路过目标",
  repeated_pose:"四帧相似小人",sparse_contact:"采样较少",peer_retained:"同名卡复现",prior_conflict:"原格名字冲突",
  appearance_check:"外观核对",extra_change:"同时有其他变化",copies_from_queue:"队列补足份数",item_name_missing:"物品名未读清",
  item_origin_missing:"物品来源未定位",gear_history_gap:"先前装备记录有断点",seller_from_queue:"队列补足卖家",unordered:"不推断拖动方向",
  delayed_receipt:"延迟结算",receipt_from_queue:"结合此前队列核对新卡",earlier_panel:"早先面板名字不同",
  equipment_from_queue:"队列和装备格核对",shelf_refilled:"物品栏原格补位",one_sided_pose:"仅一侧有清晰小人",
  consumption_receipt:"根据物品栏与后续效果确认消耗",
  shelf_recheck:"物品栏近帧补证",
  prior_elite_excluded:"排除了同名旧精锐",
  confirmation_before_offer:"补查到三选一前的购买确认框",
  prior_seller:"初扫沿用了同格上一次出售的名字",
  copier_spent:"原有两张普通卡，拟态物质消耗后紧接三选一",
  radio_spent:"简易通讯机已消耗，抽到的同名卡按当前卡池推断",
  tier_from_elite:"参考同格保留的同名精锐和左侧重新出现的干员，定位新卡",
  pooled_income:"金币合并到账，不拆分收入",slot_refilled:"原格费用变化",
  sale_from_queue:"结合原手牌核对出售对象",
  split_income:"原来只读到合计收入，逐帧确认两次各加一金",
  displaced_unlocated:"被挤出的干员暂时没有可见位置",
  rack_recheck:"物品栏加密复查",same_tier_exchange:"同阶物品图案互换",target_from_bars:"按唯一新增装备条推断目标",
  rack_unchanged:"保留观察，不能断言取消",brief_landing:"落点仅短暂可见",
  activation_confirmed:"画面中有独立的消耗效果",target_reseen:"按小人和商店重新辨认目标",
  folded_shelf:"商店折叠，按放大后的物品栏取证",
  rechecked_outline:"按唯一空格变化回看松手前的方向框，朝向单独判断",
  brief_target:"释放前仅两帧提示，另有余额和小人图案佐证",
  panel_check:"另有操作时间重叠",no_dialog:"未见出售框",origin_from_pointer:"按下前连续停留",
  cursor_and_income:"指针停留和到账互证",income_flash:"收入很快被花掉",
  aim_conflict:"另有格位变化",pointer_conflict:"指针起点有冲突"};
 const arrows={上:"↑",下:"↓",左:"←",右:"→"};
 const links={linked:"已连起落点",rescue:"补回的拖动",residual:"未确定的拖动",pair:"只认出手牌互换",direction:"有候选朝向",
  shopCheck:"商店补查",buyRecovered:"补回购买",buyName:"购买补名",linkedBuy:"已记录的购买",recheck:"拖动补查",
  bonus:"补回合成",rewardLink:"奖励关联补查",unknownReward:"奖励来源待核",quickSale:"快速出售",
  fieldSale:"场上出售补查",resumed:"地图预览前后",coupon:"促销券三选一",inferredMerge:"推断成分待核",
  queued:"连锁奖励顺序待核",onSale:"售出后招募",
  checkout:"末笔购买补查",
  beforeRoll:"货架变化前的购买",roll:"刷新补查",rollCost:"刷新费用待核",notRoll:"排除主动刷新",
  possibleCredit:"奇迹可能返还免费刷新",
  rollContext:"扣款与商店动画复核",
  buyBalance:"购买补名，结算待核",
  gearMerge:"领取奖励时合成装备",delayedGear:"占格至下回合",
  plaqueCheck:"阶数牌遮挡复核",
  handGlow:"折叠时备战区亮起",
  selfAim:"原地选向复核",
  stationary:"原位小人复核",bondUse:"盟约与目标补查",crossedHand:"备战区图案互换",shelfDrop:"物品栏松手补查",
  itemIcon:"物品图标补名",useReceipt:"消耗与后续效果",
  dragTitle:"详情字形与换回",
  handLanding:"备战区与场上互换复核",
  itemDetail:"物品详情与到账",
  gearEdge:"跨回合装备减少",
  briefHand:"快速整理备战栏",
  pocketCheck:"装备格交叉核对",
  gearGap:"先前装备有断点",
  tokenMove:"召唤物移动",tokenBoard:"召唤物棋盘坐标",tokenCheck:"召唤物面板待核",
  tokenFacing:"召唤物朝向证据",
  aimCheck:"方向二次复核",aimClash:"方向环与箭头不符",
  releasePath:"松手轨迹补判",
  boardCell:"已换算棋盘坐标",mirroredBoard:"首领战镜像换算",noBoardDir:"棋盘朝向待核",customTier:"自选干员阶数复核",
  cursorSale:"间接出售待核",
  rapidSale:"收卡后立即卖出",saleKept:"弹窗后仍在原格",pairedSwap:"同一面板再次拖动",receiptSlot:"补查购买落点",
  browsed:"三选一改选",
  conflict:"方向冲突",shield:"机动盾牌方向变化",swap:"干员互换",history:"实例有变化",indirect:"间接定位精锐",check:"开战对照有疑点",bridge:"跨轮遮挡核对",
  sold:"出售关联实例",replaced:"卖出即补位",receipt:"队列补足收卡位置",turn:"原地转向",press:"指针辅助定位",
  idle:"未见生效或重复选向",inplace:"原格选向未定",loose:"拖动缺落点或画面",discontinuity:"中间漏帧",
  rack:"物品栏加密复查",cross:"同阶物品换位",steadyGear:"物品未见生效",barTarget:"装备条推断目标",briefGear:"物品短暂落点",
  itemSource:"物品来源线索",sourceReview:"来源与操作复核",itemFollowup:"松手后复核",sourcePart:"连续拖动片段",
  usedEffect:"消耗品效果复查",
  redButton:"替换键变为确认",refillBanner:"满栏自动补位",
  gearTitle:"物品待核 · 名称",gearShelf:"物品待核 · 原位或落点",gearTarget:"物品待核 · 目标",gearEffect:"物品待核 · 效果",
  guard:"可移动盾牌相关",
  settled:"落地后复查",overflowUnit:"满手牌挤出",handMerge:"备战区合成复查",
  wideTray:"折叠时的物品栏",pointedMove:"按下与落点复查",handDrop:"同费上场与补位",
  ice:"冰层补查",unfreeze:"解冻",
  panelRestore:"蓝色地形拖动补查",readySeries:"连续切换准备",
  briefReady:"按钮补查",directReady:"可能准备 · 直接转场",lockOnly:"仅见锁定画面",cancelReady:"取消准备",
  replace:"打开替换弹窗",changedGear:"替换结果有证据",panelName:"详情框模板补名",panelCheck:"详情模板复核",trackedGear:"已关联目标的装备与消耗",trackedTemp:"已关联物品换位",unknownGear:"物品使用结果待核"};
 Object.assign(groups,links);
 const keyOf=q=>q.track, unit=q=>q.track&&["move","drag"].includes(q.action)&&q.verb!=="item_reorder";
 const bound=q=>unit(q)&&q.track.applied&&q.track.verb!=="pair";
 const paired=q=>unit(q)&&q.track.applied&&q.track.verb==="pair";
 const view=q=>film.get(q.round).track;
 const landing=q=>view(q).landings.find(x=>x.promotion===q.id);
 const facingDiff=x=>x.facing&&x.observed_facing&&x.facing!==x.observed_facing;
 const mismatch=x=>x.status!=="match"||facingDiff(x);
 const affected=q=>view(q).opening?.filter(x=>mismatch(x)&&
   (q.track?.ref===x.ref&&x.ref||q.track?.dest===x.slot||q.track?.origin===x.slot));
 const refs=q=>{
  const t=keyOf(q);
  return [...new Set([t?.ref,t?.peer,t?.target_ref,t?.replaced_ref,t?.gap?.ref,t?.settled?.plan.displaced,t?.overflow_return?.ref,
    ...(t?.sources||[]).map(x=>x.ref),landing(q)?.ref].filter(Boolean))]
 };
 const tally=new Map();
 for(const e of flattened)for(const ref of refs(e))tally.set(ref,1+(tally.get(ref)||0));
 const fns={
  shopCheck:q=>q.receipt,buyRecovered:q=>q.receipt?.recovered,
  buyName:q=>q.action==="buy"&&(q.receipt?.accepted||q.receipt?.identity_only),
  buyBalance:q=>q.receipt?.identity_only,
  gearMerge:q=>q.track?.forge,delayedGear:q=>q.track?.flags.includes("delayed_equipment"),
  plaqueCheck:q=>q.track?.plaque_check,
  handGlow:q=>q.track?.evidence?.press_glow,
  selfAim:q=>q.track?.reorient,
  stationary:q=>q.track?.stationary,
  gearEdge:q=>q.gear_edges?.length,
  briefHand:q=>q.additional==="brief_hand",
  pocketCheck:q=>q.track?.rack?.result.contact,
  gearGap:q=>q.track?.flags.includes("gear_history_gap"),
  tokenMove:q=>q.action==="token_move",tokenBoard:q=>q.action==="token_move"&&q.board_view,
  tokenCheck:q=>q.action==="token_panel",
  tokenFacing:q=>q.track?.token?.aim,
  aimCheck:q=>q.track?.aim_check,aimClash:q=>q.track?.aim_check?.result.conflict,
  releasePath:q=>q.track?.aim_check?.samples?.length,
  boardCell:q=>unit(q)&&q.board_view,mirroredBoard:q=>unit(q)&&q.board_view?.mirrored,
  noBoardDir:q=>unit(q)&&q.board_view&&q.candidate?.missing.includes("dir"),
  customTier:q=>q.track?.flags.includes("custom_tier"),
  linkedBuy:q=>q.receipt?.proof.linked.length,
  recheck:q=>["covered_ready","brief_hand"].includes(q.additional)||q.track?.evidence?.shared||q.track?.evidence?.fringe,
  quickSale:q=>["quick_sale","sale_before_roll"].includes(q.additional),
  cursorSale:q=>q.track?.applied&&q.action==="sale_window",
  rapidSale:q=>q.track?.evidence?.rapid_receipt&&["sell","sale_window"].includes(q.action),
  saleKept:q=>q.track?.basis==="sale_retained",pairedSwap:q=>q.track?.basis==="paired_swap",
  receiptSlot:q=>(q.receipt?.recovered||q.track?.evidence?.delayed_purchase)&&q.track?.applied&&["hand_gain","shelf_gain"].includes(q.track?.basis),
  checkout:q=>q.additional==="checkout",
  beforeRoll:q=>q.additional==="before_roll",roll:q=>q.roll,
  rollCost:q=>["credit_visible","uncertain"].includes(q.roll?.status),
  possibleCredit:q=>!!q.roll?.possible_grant,
  notRoll:q=>["freeze","unfreeze","same","purchase_only","item","reward_return"].includes(q.roll?.status),
  rollContext:q=>!!q.roll?.context,
  bonus:q=>q.supplemental,rewardLink:q=>q.reward_link,
  fieldSale:q=>q.proof?.quick?.field,resumed:q=>q.reward_link?.modal,coupon:q=>q.reward_link?.used,
  inferredMerge:q=>q.automatic&&q.lineage?.inferred,
  bondUse:q=>q.track?.bond_use,crossedHand:q=>q.track?.flags.includes("peer_from_queue"),
  shelfDrop:q=>q.track?.rack?.result.drop,
  itemIcon:q=>q.track?.rack?.result.item_icon,useReceipt:q=>q.track?.use_receipt,
  dragTitle:q=>q.track?.detail_name,
  handLanding:q=>q.track?.hand_landing,
  itemDetail:q=>q.track?.rack?.result.detail,
  queued:q=>q.grant_group||q.reward_link?.parents,onSale:q=>q.reward_link?.reason==="sale_bonus",
  browsed:q=>q.pick,
  unknownReward:q=>(q.action==="reward"||q.pick)&&(q.lineage?.mode==="unbound"||["unbound_chess_offer","insufficient_copies","unknown_offer"].includes(q.reward_link?.reason||q.reason)),
  linked:bound,rescue:q=>bound(q)&&q.action==="drag",residual:q=>unit(q)&&!q.track.applied,
  pair:paired,direction:q=>bound(q)&&q.track.facing,
  conflict:q=>q.track?.flags.includes("direction_conflict")||affected(q)?.some(x=>!x.shield&&facingDiff(x)),
  shield:q=>affected(q)?.some(x=>x.shield&&facingDiff(x)),
  swap:q=>bound(q)&&q.track.verb==="swap",history:q=>q.track?.applied,indirect:q=>q.automatic&&!["pose","temporal_pose"].includes(landing(q)?.basis),
  sold:q=>["sell","sale_window"].includes(q.action)&&q.track?.applied,replaced:q=>q.track?.basis==="sale_refilled",
  receipt:q=>q.track?.flags.includes("receipt_from_queue"),
  press:q=>q.track?.flags.includes("origin_from_pointer"),turn:q=>bound(q)&&q.track.verb==="turn",
  idle:q=>unit(q)&&!q.track.applied&&["reselected","held","unchanged"].includes(q.track.basis),
  inplace:q=>unit(q)&&!q.track.applied&&q.track.basis==="same_position",
  loose:q=>unit(q)&&!q.track.applied&&!fns.idle(q)&&!fns.inplace(q),
  discontinuity:q=>q.track?.gap,
  panelName:q=>q.track?.flags.includes("name_from_panel"),panelCheck:q=>q.track?.evidence?.title,
  replace:q=>q.equipment?.dialog||q.track?.item_followup?.result.dialog,changedGear:q=>q.track?.replacement,
  trackedGear:q=>q.track?.applied&&["consumed","equipped"].includes(q.track.basis),
  trackedTemp:q=>q.track?.applied&&["shelf_move","shelf_swap"].includes(q.track.basis),
  rack:q=>q.track?.rack,cross:q=>q.track?.rack?.result.kind==="cross",
  usedEffect:q=>[q.track?.rack,q.track?.source_review,q.track?.item_followup].some(x=>x?.result.kind==="consume"),
  redButton:q=>q.replace_mark||q.track?.item_followup?.result.dialog?.mark,refillBanner:q=>q.track?.replacement?.check?.banner||q.track?.replacement?.check?.refill,
  gearTitle:q=>q.item_issue?.group==="gearTitle",gearShelf:q=>q.item_issue?.group==="gearShelf",
  gearTarget:q=>q.item_issue?.group==="gearTarget",gearEffect:q=>q.item_issue?.group==="gearEffect",
  guard:q=>q.track?.guard||q.track?.basis==="returned_shield",
  settled:q=>q.track?.settled,overflowUnit:q=>q.track?.basis==="overflow_move",
  handMerge:q=>q.automatic&&landing(q)?.proof?.hand_match,
  wideTray:q=>q.track?.item_followup?.result.layout===527||q.track?.flags.includes("folded_shelf")||q.track?.replacement?.check?.layout===527,
  pointedMove:q=>["pointed_swap","pointed_landing","directed_swap"].includes(q.track?.basis)||q.track?.flags.includes("rechecked_outline"),
  handDrop:q=>["hand_exchange","hand_refilled"].includes(q.track?.basis),
  ice:q=>q.button_check==="button_ice",unfreeze:q=>current(q)?.observed.action==="unfreeze",
  panelRestore:q=>q.panel_check,readySeries:q=>q.flags.includes("ready_series"),
  briefReady:q=>q.button_check==="button_recheck",directReady:q=>q.button_check==="direct_lock",
  lockOnly:q=>q.button_check==="lock_only",cancelReady:q=>q.action==="ready"&&q.ready===false,
  steadyGear:q=>q.track?.basis==="rack_steady",briefGear:q=>q.track?.rack?.result.brief||q.track?.item_followup?.result.brief,
  barTarget:q=>q.track?.flags.includes("target_from_bars"),
  itemSource:q=>["item_drag","equip"].includes(q.action)&&q.track?.item_source,
  sourceReview:q=>q.track?.source_review,itemFollowup:q=>q.track?.item_followup,sourcePart:q=>q.track?.source_part,
  unknownGear:q=>["item_drag","equip"].includes(q.action)&&!q.track?.applied&&!fns.steadyGear(q)&&!fns.sourcePart(q),
  check:q=>affected(q)?.length||view(q).opening?.some(mismatch)&&film.get(q.round).entries.at(-1).id===q.id,
  bridge:q=>view(q).bridges.length&&film.get(q.round).entries.find(x=>x.track)?.id===q.id
 };
 const matches=(q,k)=>Object.hasOwn(fns,k)&&!!fns[k](q);
 let chosen=null,back=null,phase="after";
 const button=(text,fn,cls="")=>{const b=el("button",text,cls);b.onclick=fn;return b};
 const probe=(s,t)=>button(s+"  "+clock(t),()=>seek(t),"smallbtn");
 const named=q=>{
  if(q.track?.token)return (q.track.applied?"召唤物移动 · ":"召唤物面板待核 · ")+q.name;
  if(q.receipt?.identity_only)return "购买补名 · 结算待核 · "+q.receipt.name;
  if(q.receipt?.accepted)return (q.receipt.recovered?"补回购买 · ":"购买补名 · ")+q.receipt.name;
  if(q.receipt?.proof.linked.length)return "已有购买记录 · "+(q.receipt.name||"待核");
  const t=q.track;if(!t)return "";
  if(t.basis==="shield_swap")return "与持盾者换位 · "+t.name;
  if(t.basis==="shield_grant")return "部署并获得盾牌 · "+t.name;
  if(t.basis==="shield_cross")return "与盾牌换位 · "+t.name;
  if(t.basis==="returned_shield"||t.basis==="shield_hand")return "盾牌回手 · "+t.name;
  if(t.basis==="overflow_move")return "满手牌挤出 · "+t.name;
  if(t.guard)return (t.guard.landing?"盾牌回收 · ":"移入盾牌格 · ")+t.name;
  if(paired(q))return "互换 · "+t.names.join(" / ");
  if(t.basis==="rack_steady")return "未见生效 · "+t.name;
  if(t.source_part)return "连续拖动中 · "+t.name;
  if(t.reorient){
   const a=t.reorient.result;
   return ({turn:"原地转向",repeat:"重复选向",observed:"仅见新朝向"})[a.mode]+" · "+a.name+" "+(a.prior||"？")+" → "+a.side;
  }
  if(t.rack?.result.kind==="cross")return "同阶互换 · "+t.name;
  if(t.action==="item_drag"&&t.applied)return (t.verb==="item_reorder"?"补回 · 整理物品":"补回 · 使用物品")+" · "+(t.name||"名称未读清");
  if(bound(q))return (q.action==="drag"?"补回 · ":"")+(label[t.verb]||"移动")+" · "+t.name+(arrows[t.facing]||"");
  if(!q.name&&t.name)return (label[q.action]||q.action)+" · "+t.name;
  return ""
 };
 const path=q=>{
  const t=q.track;
  if(t?.token)return t.applied?spot(t.origin)+(t.peer?" ↔ ":" → ")+spot(t.dest)+(t.other?" · "+t.other:""):names[t.basis];
  if(paired(q))return t.pair.map(spot).join(" ↔ ")+" · 起手方未知";
  if(t?.item_followup||t?.source_review)return spot(t.origin)+(t.dest?" → "+spot(t.dest):" · 未见生效")+(t.target?" · "+t.target:"");
  if(t?.rack)return spot(t.origin)+(t.dest?(t.peer?" ↔ ":" → ")+spot(t.dest):" · 图案未变")+
    (t.target?" · "+t.target:"")+(t.rack.result.brief?" · 极短落点":"");
  if(bound(q))return spot(t.origin)+(t.verb==="turn"?"":(t.peer?" ↔ ":" → ")+spot(t.dest))+
   (t.other?" · "+t.other:"")+(t.facing?" · 朝"+t.facing:"")+(t.ref?" · "+t.ref:"");
  return ""
 };
 const keywords=q=>[...refs(q),q.track?.origin,q.track?.dest,q.track?.name,q.track?.other,q.track?.target,
          names[q.track?.basis],q.track?.basis,q.track?.facing,q.track?.replacement?.lost,q.receipt?.name,q.candidate?.intent.t,
          q.track?.guard?"涤火杰西卡 盾牌":"",q.track?.guard?.owner_ref].join(" ");
 function clear(){
  chosen=null;back=null;$("follow").hidden=true;
 }
 function follow(ref,name){
  if(!tally.has(ref))return;
  if(!chosen)back={round,filter:$("kind").value,state:$("status").value,text:$("query").value,key:active?.key};
  chosen=ref;
  $("follow").hidden=false;$("historyTag").textContent=(name||"实例")+" · "+ref+"　"+tally.get(ref)+" 条";
  $("query").value="";$("kind").value="";$("status").value="";
  setRound(0);resetList(active?.key)
 }
 $("clearRef").onclick=()=>{
  const old=back;clear();if(!old)return;
  $("query").value=old.text;$("kind").value=old.filter;$("status").value=old.state;
  setRound(old.round);resetList(old.key)
 };
 for(const [k,title]of [["","全类"],["rescue","补回"],["residual","待核拖动"],["promote","合成"],["conflict","方向冲突"]]){
  const b=button(title,()=>{clear();$("kind").value=k;$("query").value="";$("status").value="";resetList()});
  b.dataset.kind=k;b.disabled=!!k&&!flattened.some(q=>isKindLocal(q,k));$("quick").append(b)
 }
 function isKindLocal(q,k){return k==="promote"?q.automatic:matches(q,k)}
 $("quick").hidden=false;
 function highlight(){for(const b of $("quick").children)b.classList.toggle("on",!chosen&&b.dataset.kind===$("kind").value)}
 function identify(c){
  if(!c)return "无记录";
  return [c.name||"未读清",c.ref,c.elite?"精锐":"",c.facing?"朝"+c.facing:"",c.continuity?"跨轮核对":"",
          ...(c.gear||[]).map(x=>x?.name||"装备未知")].filter(Boolean).join(" · ")
 }
 function chip(ref,name){
  const count=tally.get(ref)||0;
  const b=button((name||"未读清")+"  "+ref+"  ×"+count,()=>follow(ref,name),chosen===ref?"on":"");
  b.disabled=!count;return b
 }
 function tile(s,c,q,own,peer){
  const panel=phase==="final"?view(q).opening?.find(x=>x.slot===s):null;
  const related=c&&[own,peer].includes(c.ref);
  const returned=q.track?.settled?.plan;
  const g=q.track?.guard||(returned?.shield?{source:returned.dest,result:returned.shield,before:[]}:null);
  const shield=g&&((phase==="before"&&g.source===s)||(phase==="after"&&g.result===s));
  const filled=phase==="after"&&q.track?.basis==="hand_refilled"&&q.track.origin===s;
  const content=c?identify(c):shield?"涤火杰西卡的盾牌":filled?"原格有同费补位物，身份未确认":panel?.observed?"开战实见 "+panel.observed:"未记录";
  const focus=phase!=="final"&&q.track?.applied&&
    [q.track.origin,q.track.dest,...(q.track.pair||[]),...(q.track.sources||[]).map(x=>x.slot)].includes(s);
  const b=c&&tally.has(c.ref)?button("",()=>follow(c.ref,c.name)):el("div");
  b.className="tile"+(!c&&!shield&&!filled?" vacant":"")+(panel&&mismatch(panel)?" doubt":related||c&&chosen===c.ref?" here":focus||shield?" was":"");
  b.dataset.slot=s;b.title=spot(s)+"　"+content;b.setAttribute("aria-label",b.title);
  const coord=el("div",s.includes(",")?s:spot(s),"coords");
  if(c)coord.append(el("b",(c.elite?"★":"")+(arrows[c.facing]||"")+(c.continuity?"·":"")));
  b.append(coord);
  if(c){
   b.dataset.ref=c.ref;b.append(el("span",c.name||"未读清","unit"),el("span",c.ref+(c.gear?.length?" +"+c.gear.length:""),"sn"));
  }else if(shield)b.append(el("span","盾牌","unit"),el("span",phase==="before"&&!g.before.length?"间接定位":"涤火杰西卡","sn"));
  else if(filled)b.append(el("span","同费补位","unit"),el("span","身份待核","sn"));
  else if(panel?.observed)b.append(el("em","? "+panel.observed));
  return b
 }
 function grid(q,t,slots){
  const field=$("field");field.replaceChildren();
  for(const y of [12,11,10,9,"h","t"]){
   const lane=el("div","","lane"+(y==="h"?" hand":y==="t"?" shelf":""));
   for(let x=0;x<(y==="t"?5:10);x++){
    const s=typeof y==="number"?x+","+y:y+x;
    lane.append(tile(s,slots[s],q,t?.ref,t?.peer||t?.target_ref))
   }
   field.append(lane)
  }
 }
 function compare(q,r){
  const box=$("openingNotes");box.replaceChildren();
  const check=r.opening||[],verified=check.filter(x=>x.observed);
  $("openingCount").textContent=r.opening?check.filter(x=>x.status==="match").length+" / "+verified.length+" 个可读名字一致　·　"+
    check.filter(x=>x.status==="unverified").length+" 个仅队列可见":"开战画面不可靠，本轮跳过";
  box.append(probe("本轮开战",film.get(q.round).end));
  for(const s of check.filter(mismatch)){
   const text=s.status==="match"?s.predicted+"　"+(s.facing_basis==="release"?"部署":"沿用")+"朝"+s.facing+" / 开战朝"+s.observed_facing+
       (s.shield?"，与"+spot(s.shield)+"机动盾牌方向一致，单独核对":""):
      (s.predicted||"队列缺失")+" / "+(s.observed||"开战未读清");
   box.append(el("span",spot(s.slot)+"　"+text,s.shield&&s.status==="match"?"mint":"risk"))
  }
  if(r.camera){
   box.append(el("span",({same:"沿用原棋盘朝向",mirror:"首领战棋盘左右镜像",unregistered:"镜头未对齐，清空旧位置"})[r.camera.mode],"subhead"));
   if(r.camera.times.length)box.append(probe("镜头核对",r.camera.times.at(-1)));
  }
  for(const p of r.bridges){
   box.append(el("span",p.name+" · "+spot(p.slot)+" · "+(p.hand_move?"上轮整理后，本轮再次看到":p.reidentified?"重新识别名字，重建编号":p.passed?"跨轮外观一致":"跨轮未确认"),"subhead"),
      probe("上轮",p.before.at(-1)),probe("本轮",p.after[0]))
  }
  for(const h of r.gear_edges||[]){
   const items=h.earlier.map(s=>s||"未读清").join("、");
   const hint=h.new.count?"，剩余装备待核":"，去向待核";
   box.append(el("span",h.name+" · "+spot(h.slot)+" · "+h.old.count+" 件 → "+h.new.count+" 件。上轮携带 "+items+hint,"subhead"),
     probe("上轮装备条",h.old.times.at(-1)),probe("本轮装备条",h.new.times[0]));
  }
  if(r.gaps.length){
   const d=el("details");d.append(el("summary","本轮另有 "+r.gaps.length+" 次槽位修正"));
   const list=el("div","","row");
   for(const g of r.gaps)list.append(probe((g.reason==="unseen_reorder"?"缺中间帧 "+spot(g.prior)+" → ":"")+spot(g.slot)+" · "+(g.name||g.ref),g.t));
   d.append(list);box.append(d);
  }
 }
 function describe(q,t,r){
  const detail=$("detailQueue"),text=$("trackInfo"),head=$("trackTitle");
  detail.hidden=!t;detail.replaceChildren();text.replaceChildren();
  const rc=q.receipt;
  const notes={already_recorded:"同槽已有购买记录",shop_interrupted:"期间发生其他操作或画面中断",card_unread:"名字未读清",
   card_conflict:"卡面读数冲突",other_cards_changed:"其他商品变化未排除",limit_unresolved:"容量限制待核",
   no_confirmation:"未读到确认框",cost_unverified:"支付未验证",level_or_refresh:"等级或刷新次数变化",
   balance_conflict:"即时扣款与前后余额不符"};
  let receipt="";
  if(q.roll&&!t){
   const p=q.roll,grant=p.possible_grant;
   const explanation={credit_visible:"免费次数前后均为 "+p.credit+"，未直接观察到扣次",uncertain:"变化原因待核",
    active:p.payment==="free"?"免费次数减少 1":"资金减少 1",item:"物品效果换牌",purchase_only:"仅购买",
    same:"货架未变",freeze:"冻结",unfreeze:"解冻",reward_return:"领奖结束，回到已冻结的商店"};
   const parts=["换卡 "+p.changed.length+" 格",explanation[p.status]];
   if(p.context==="reward_return")parts[0]="确认 "+p.linked.length+" 组奖励";
   if(p.context==="ice")parts.push("与已记录的冻结按钮和卡面一致，未重复计数");
   if(p.confirmed_s!=null)parts.push((p.context==="covered_balance"?"遮挡前余额":"提前读到扣款")+" "+p.debit.before+" → "+p.debit.after);
   if(grant)parts.push("队列中有"+grant.members.map(m=>m.name+"（"+spot(m.slot)+"）").join("、")+
    "，奇迹可能在刷新后返还 1 次。付款方式仍待确认");
   detail.hidden=false;head.textContent="商店变化复核";head.className=fns.rollCost(q)?"risk":"mint";
   text.textContent=parts.join(" · ");
   detail.append(el("strong",head.textContent+"　"),el("span",text.textContent));
   return
  }
  if(rc){
   const p=rc.proof;
   receipt=["商店第 "+(rc.slot+1)+" 格",rc.name||"商品未定","售价 "+(rc.price??"？"),
    rc.immediate?"即时扣款 "+rc.immediate.paid+"（"+rc.immediate.before+" → "+rc.immediate.after+"）":"前后净支出 "+(rc.paid??"？"),
    "确认框 "+p.covers.length+" 帧","售罄 "+p.after.length+" 帧",...rc.reasons.map(k=>notes[k]||k)].join(" · ");
   if(rc.immediate&&rc.paid!=null&&rc.immediate.paid!==rc.paid)receipt+=" · 期间净支出 "+rc.paid;
   if(rc.reward_bridge)receipt+=" · 购买确认后紧接三选一";
   if(rc.identity_only)receipt+=" · 仅补商品名，保留结算疑点";
   if(p.full)receipt+=" · "+({roster_full:"干员已满",equipment_full:"装备已满"}[p.capacity]||"容量提示");
   if(p.comparisons.length)receipt+=" · 邻格比对 "+p.comparisons.map(v=>v.art>=.84&&v.detail>=.69?
    "图 "+v.art.toFixed(2):v.title>=.94&&v.symbol>=.92?"名称和职业 "+v.title.toFixed(2):"待核").join(" / ");
   if(!t){
    detail.hidden=false;head.textContent=rc.recovered?"补回购买候选":p.linked.length?"已记过这次购买":"商店变化待核";
    head.className=rc.accepted?"mint":"risk";text.textContent=receipt;
    detail.append(el("strong",head.textContent+"　"),el("span",receipt),el("div","保留初次观察。未用这次补查改写干员入手位置。","muted"));
    return
   }
  }
  head.textContent=t?(paired(q)?"无向互换":t.applied?"队列候选":"保留线索")+"　"+(path(q)||q.name||label[q.action]):"本轮队列";
  head.className=t&&!t.applied?"risk":"mint";
  if(!t){text.textContent="这条记录不更新实例队列。可切换查看本轮起始记录和末次状态。";return}
  const aim=t.evidence?.compass;
  let msg=[names[t.basis]||t.basis,...t.flags.map(x=>hints[x]||x)];
  if(t.token){
   msg.push("标题匹配 "+t.token.titles.length+" 帧");
   if(t.token.owners)msg.push("可能的召唤者 "+t.token.owners.map(x=>x.name+" "+spot(x.slot)).join(" / "));
   if(t.token.late_hand)msg.push("落点动画结束后连续三帧补证");
   if(t.token.aim)msg.push("召唤物方向环、指针和落地箭头一致 · 朝"+t.token.aim.side);
   else if(t.applied&&t.dest?.includes(","))msg.push("召唤物方向证据不足，留空");
   if(t.applied)msg.push("编号只对应本次拖动，不推断朝向或跨回合身份");
  }
  if(t.forge){
   const u=t.forge.hit;
   msg.push(u.name+"（"+spot(u.slot)+"）卸下 "+u.prior+"，合成 "+t.ref+" → "+spot(u.dest));
  }
  if(t.plaque_check){
   const p=t.plaque_check.plan;
   msg.push(p.name+" · "+spot(p.slot)+(p.mode==="covered"?" 前后为同一名干员":" 换回手牌"));
  }
  if(q.item_issue)msg.push((t.title_hint?"初扫 · ":"")+q.item_issue.reason);
  if(t.item_source?.items){
   const s=t.item_source;
   for(const v of s.items){
    const label=v.kind==="trait"?"干员特质":v.kind==="buy"?"商店购入":"获得记录";
    const relation=v.event===s.linked?"同一件":t.source_review?.result?.source==="other_copy"?"同名的另一件":"可用候选";
    msg.push([label,v.source,spot(v.slot),v.ref,relation].join(" · "));
   }
   for(const v of s.pools)msg.push(v.source+" "+v.before+" → "+v.after+" · 跨过 "+v.crossed.length+" 档 · 候选 "+v.names.join(" / ")+"（不能确定具体哪件）");
  }
  const follow=t.item_followup?.result, readback=follow||t.source_review?.result;
  if(readback){
   const r=readback, cards=arr=>arr.map(x=>x||"·").join(" ");
   if(follow)msg.push("松手后复核 · "+(r.layout===527?"折叠物品栏":"物品栏")+" · "+r.name);
   msg.push("物品栏  "+cards(r.left)+"  →  "+cards(r.right)+(r.masked?" · 已核对被血条遮住的等级":""));
   if(r.bars)msg.push(r.target+" · 装备格 "+r.bars[0].count+" → "+r.bars[1].count);
   if(r.dialog){
    const d=r.dialog;
    msg.push("替换框 · "+d.options.join(" / ")+" · "+(d.cancelled?"关闭后物品仍在":"换下 "+d.options[d.mark.idx]));
   }
   if(r.refill)msg.push("使用后原格补入物品，分别跟踪两件");
   if(r.wallet)msg.push("资金 "+r.wallet.before+" → "+r.wallet.after+(r.amount?" · 币值 "+r.amount.value:"")+
     (r.wallet.refresh?" · 随后刷新扣至 "+r.wallet.refresh.after:""));
   if(r.parts?.length)msg.push("连续拖动共 "+(r.parts.length+1)+" 段，仅松手时记一次操作");
  }
  if(t.source_part)msg.push("本段未松手，跳到「连续拖动 · 松手」可看最终位置");
  if(t.item_landing)msg.push("同一干员在物品遮挡前后出现，保留原实例 "+t.ref);
  if(t.title_hint)msg.push("只读出标题「"+t.title_hint.name+"」，未绑定实例，也未计入动作");
  if(t.flags.includes("gear_history_gap"))msg.push("本次装备可以核对，之前装备的变化原因未确定");
  if(t.rack?.result.repeated)msg.push("拖起前两帧与松手后三帧物品图案相同，未记入玩家动作");
  if(t.rack?.result.contact){
   const c=t.rack.result.contact;
   msg.push((c.prior?"与刚落地的干员编号一致":"前后目标一致")+" · 空格悬停后装备条增加 · "+c.ref);
  }
  if(t.evidence?.press_glow)msg.push("商店折叠，按备战区亮起前的连续站位复核");
  if(t.reorient){
   const a=t.reorient.result;
   const from={arrow:"原箭头",queue:"同一实例的上次朝向"}[a.source]||"原方向不明";
   msg.push(from+" · "+(a.prior||"？")+" → "+a.side+" · 方向环 "+a.times.length+" 帧"+(a.confirmed?" · 落地箭头相符":""));
   if(a.mode!=="turn")msg.push("只记录画面状态，不增加移动动作");
  }
  if(t.evidence?.delayed_purchase){
   const r=t.evidence.delayed_purchase.result;
   msg.push("同一商品持续显示确认框，售罄后扣 "+r.paid+" 金，"+r.times.length+" 帧确认唯一新增格 "+r.slot);
  }
  if(t.aim_check){
   const a=t.aim_check.result;
   const how={chevron:"方向环连续亮起",pointer:"方向环和指针一致",landing:"亮边和落地箭头一致",orange:"落地箭头连续出现",swipe:"方向框消失前后的指针轨迹"};
   msg.push(how[a.method]+" · "+a.side+" · "+a.times.length+" 帧");
   if(a.method==="swipe")msg.push("未拍到选中亮边。指针快速横拖，落地后同侧出现橙色轮廓，请核对方向");
   if(a.faded)msg.push("方向环和指针一致。反向橙色区域可能是地形或落地光效，请回看原片核对");
   if(a.transient)msg.push("松手前亮边与指针一致，已排除缩放时的短暂箭头"+(a.transient.later.length?"。落地后方向一致":""));
   if(a.conflict)msg.push("与落地箭头"+[...new Set(t.evidence.compass.arrows.map(v=>v[1]))].join("、")+"冲突，暂不填方向");
  }
  if(q.board_view&&q.candidate?.intent.to?.area==="board"){
   const {to,dir}=q.candidate.intent;
   msg.push((q.board_view.mirrored?"镜像换算":"坐标换算")+" · 引擎第 "+to.row+" 行、第 "+to.col+" 列",
    dir?"引擎方向 "+dir:"引擎方向待核");
  }
  if(q.replace_mark)msg.push((q.replace_mark.idx===0?"左":"右")+"侧变为确认销毁，红框连续 "+q.replace_mark.times.length+" 帧");
  if(t.replacement?.check?.banner)msg.push("物品溢出提示变为普通满栏，同阶物品补位");
  if(t.replacement?.check?.refill?.kind==="delayed")msg.push("关闭面板时原图标仍在，随后有新物品补位");
  if(t.replacement?.check?.refill?.kind==="covered")msg.push("首格阶数被遮挡，溢出提示和其他四格图案共同确认补位");
  if(t.use_receipt?.roll)msg.push("人事部记录触发特殊刷新，六格换卡且资金和免费次数未变");
  if(t.use_receipt?.merge)msg.push("拟态物质、两张原卡和合成后的同名小人已关联");
  if(t.detail_name){
   const a=t.detail_name;
   const source=a.anchor==="press"?"按下位置":"拖起前的小人";
   const rule={poses:"两格落地小人",cross:"双向图案匹配",hand:"备战区与场上两格变化",return:"两张原卡重新换回"};
   msg.push((a.prior?"换回时的标题":"详情字形")+" · "+a.name+"，"+a.times.length+" 帧一致，"+source+"与队列相符");
   msg.push(t.applied?rule[a.method]+"，方向圈复核通过":"只保留观察，未加入移动动作");
  }
  if(t.self_drop)msg.push("提起后仍在原格。方向圈指向"+t.self_drop.selected+"，未证实转向，保留观察");
  if(t.bench){
   const p=t.bench;
   const note={empty:"移到空格",covered:"原费用牌被挡，按前后小人复核",copies:"同名两张同步落下，按不同实例互换",cross:"两张小人交叉匹配"};
   if(p.method==="held")msg.push("备战区第 "+(+p.src.slice(1)+1)+" 格的小人仍在，未记移动");
   else msg.push("备战区第 "+(+p.src.slice(1)+1)+" 格 → 第 "+(+p.dest.slice(1)+1)+" 格 · "+note[p.method]);
   if(p.template)msg.push("第 "+(+p.template.slice(1)+1)+" 格留作外观模板，实例未移动");
   if(p.peer)msg.push(p.ref+" 与 "+p.peer+" 各自保留装备");
  }
  if(t.hand_landing){
   const a=t.hand_landing;
   msg.push((a.source==="panel"?"本局面板模板":"拖动标题")+" · "+a.name+" 与 "+a.peer+" 同为 "+a.tier+" 费");
   if(a.copies)msg.push("同名互换推断 · "+a.ref+" 上场，"+a.other_ref+" 回手。两格同步落位，各自保留装备");
   else msg.push(t.applied?"松手后三帧中两格都发生变化，方向圈与落点相符":"松手后三帧两格均未变，只保留观察");
  }
  if(t.replacement?.check?.from_options)msg.push("按弹窗姓名和两件旧装备确认唯一目标");
  if(t.replacement?.check?.merge)msg.push("拟态物质换入后立即合成精锐");
  if(t.replacement?.check?.layout===527)msg.push("按折叠商店的物品栏核对替换");
  if(t.overflow_return){
   const r=t.overflow_return;
   msg.push("此前被挤出的 "+r.name+" "+r.ref+" 在"+spot(r.slot)+" 再次出现，沿用原编号。这次拖动仍待核。");
  }
  if(t.stationary){
   const a=t.stationary.result;
   msg.push(a.name+" 仍在原位，已核对 "+Object.keys(a.current).join("、")+"，仅记观察");
  }
  if(t.rack?.result.item_icon){
   const a=t.rack.result.item_icon;
   msg.push("其他录播物品图标 · "+t.name+"，两帧匹配分 "+a.scores.map(x=>x.toFixed(2)).join(" / ")+"，请复核");
  }
  if(t.rack?.result.detail){
   const r=t.rack.result,a=r.detail;
   const source={glyph:"详情字形",panel:"本局模板",trace:"初扫物品名"};
   msg.push(source[a.source]+" · "+a.name+"，"+a.times.length+" 帧，目标 "+r.target);
   if(a.strip)msg.push("备战区 "+a.strip.slot+" 的小人，拖起前 "+a.strip.before.length+" 帧与落定后 "+a.strip.after.length+" 帧逐对吻合");
   if(r.effect?.kind==="income")msg.push("余额 "+r.effect.before+" → "+r.effect.after+"，物品原格和接收干员已核对");
  }
  if(t.rack?.result.drop){
   msg.push("物品栏高亮消失，指针落在原空格。费用牌从原格移至新格");
   if(!t.rack.result.title&&!t.rack.result.item_icon)msg.push(t.name?"物品名取自队列，需复核":"只确认了格子变化，物品名仍待核");
  }
  if(t.bond_use){
   const proof=t.bond_use.result;
   msg.push("目标取自上一回合阵容，已核对悬停、物品消耗和目标前后图案");
   if(proof.offer)msg.push("选项均符合目标第一盟约 · "+proof.options.join(" / "));
   if(proof.possible)msg.push("新卡按第一盟约和费用推测为 "+proof.possible+"，未作实见入账");
  }
  if(t.settled){
   const p=t.settled.plan;
   msg.push("松手后复查 "+t.settled.after.length+" 帧");
   if(t.settled.method==="reserve_cross")msg.push("两格图案互换，拖起的小人出现在新位置。另一张卡的名字取自已有队列");
   if(p.shield)msg.push("盾牌回到"+spot(p.shield),"相邻的涤火杰西卡 "+p.adjacent.map(spot).join("、")+"，未指定归属");
   if(p.displaced)msg.push("离开原格 "+identify(t.before[p.dest]));
   if(!t.facing)msg.push("未确认朝向");
  }
  if(t.guard){
   const g=t.guard;
   msg.push("涤火杰西卡 "+g.owner_ref+" 的盾牌",(g.source?spot(g.source):"部署时生成")+" → "+(g.result?spot(g.result):"离开棋盘，去向不明"));
   if(g.current)msg.push("落地后干员和盾牌同时可见 "+g.current.length+" 帧");
   if(g.before.length)msg.push("移动前盾徽匹配 "+g.before.length+" 帧");
   else if(g.source)msg.push("按移位后图案和费用牌反查，原格被遮挡");
   if(g.landing)msg.push("费用牌重现，和盾牌同时可见 "+g.arrival.length+" 帧");
   if(g.cover)msg.push("盾徽被前排挡住，核对盾牌上沿、干员头部与血条位置");
  }
  if(t.rack){
   const r=t.rack.result;
   msg.push("物品栏前后 "+r.before.length+" / "+r.after.length+" 帧","指针停留 "+r.press.length+" 帧");
   if(r.bars)msg.push("装备条 "+r.bars[0].count+" → "+r.bars[1].count);
   const a=r.effect;
   if(a?.kind==="staff")msg.push("新商店连续出现 "+a.slots.length+" 张"+a.name,"金币 "+a.gold+"、免费次数 "+a.free+" 均未变","不计主动刷新");
   if(a?.kind==="income")msg.push("金币 "+a.before+" → "+a.after+"（+"+(a.after-a.before)+"）");
   if(a?.kind==="bond")msg.push("盟约层数 "+a.gains.map(([i,old,n])=>"第"+(i+1)+"栏 "+old+" → "+n).join("、"));
  }
  if(receipt)msg.push(receipt);
  if(q.additional==="covered_ready")msg.push("准备键遮挡期间补查到拖动");
  if(q.additional==="brief_hand")msg.push("初扫只见一帧，回原片核对拖动面板、指针和前后两格费用牌");
  if(q.additional==="split_sale")msg.push("逐帧核对两张卡和两笔各一金的收入");
  if(q.additional==="before_recruitment")msg.push("招募面板打开前核对原卡和出售收入");
  if(q.additional==="sale_before_shop")msg.push("购买前先售出一张手牌，已核对出售框、指针和收入");
  if(q.sale_continuation)msg.push("上一笔到账与下一张卡的出售框重合。保留观察，不另计出售");
  if(q.panel_check)msg.push("蓝色地形补查 "+q.panel_check.frames+" 帧，详情框与拖动区域同时可见");
  if(q.drag_name)msg.push("拖动标题 "+q.drag_name.name+" · "+q.drag_name.frames+" 帧，最小分差 "+q.drag_name.margin.toFixed(3));
  if(q.additional==="quick_sale")msg.push("补查出售框 "+q.proof.panels.length+" 帧，余额 "+q.proof.old_gold+" → "+q.proof.gold,
    q.proof.quick.reward?"新领到的奖励和离场格为同一实例":"按两帧小人模板确认");
  if(t.evidence?.shared)msg.push("与前一次落地共用一帧");
  if(t.evidence?.fringe)msg.push("方向框轮廓复查",spot(t.evidence.fringe.slot));
  if(t.evidence?.press)msg.push("按下前停在"+spot(t.evidence.press.slot));
  if(aim)msg.push(...[["亮边",aim.selected],["落地",aim.landed]].filter(p=>p[1]).map(p=>p.join("朝")));
  if(t.applied&&!t.facing&&t.dest?.includes(",")&&unit(q))msg.push("朝向未定");
  if(t.return_to)msg.push("被替换者返回"+spot(t.return_to));
  if(t.evidence?.exit?.later)msg.push("原格稍后为"+t.evidence.exit.later.name);
  if(t.gap)msg.push("发现漏帧，"+spot(t.gap.prior)+" → "+spot(t.gap.slot)+" 之间未记录为操作");
  if(t.target_ref)msg.push("对象 "+t.target+" "+spot(t.dest));
  if(t.replacement)msg.push("替下"+t.replacement.lost+"，保留"+t.replacement.retained);
  if(t.verb==="item_reorder")msg.push(spot(t.origin)+" → "+spot(t.dest));
  if(t.action==="promote"){
   const land=landing(q);
   if(land){
    msg.push("后续"+spot(land.slot)+" · "+names[land.basis]);
    if(land.proof?.hand_match)msg.push("备战区多帧费用和小人模板一致");
    if(t.basis==="merge")msg[0]="达到合成份数";
   }else msg.push("尚未确认精锐落点")
   if(t.elite_visual){
    const v=t.elite_visual;
    const reason={confirmed:"六帧动效与实例落点一致",weak:"动效弱",close:"相邻候选分差小",receipt:"更像普通入手",
     cut:"视角变化",short:"有效帧不足",few_cells:"对照格不足",copies:"普通副本不符",occupied:"目标格不符",
     tier:"费用牌不符",identity:"小人名字冲突",conflict:"动效与落点冲突",unplaced:"尚无独立落点"};
    msg.push(reason[v.status]||"动效待核");
    const show=v.support?.length?v.offsets.find(p=>p.start===v.support[0]):v;
    if(show!==v)msg.push("更换取帧起点后 "+v.support.length+" 组与原落点一致");
    if(show.top.length)msg.push("模板分 "+show.top.map(x=>spot(x.slot)+" "+x.score.toFixed(3)).join(" / "));
   }
  }
  const body=msg.join("　·　");
  text.textContent=body;detail.append(el("strong","队列　"),el("span",body));
  if(t.action==="drag"&&t.applied)detail.append(el("div",q.additional?"初次扫描缺少这段操作，补查结果仅供复核。":"原始记录为未确认拖动，队列结果仅供复核。","muted"));
 }
 function draw(q){
  $("trail").hidden=$("ledger").hidden=!q;
  if(!q)return;
  const r=view(q),t=q.track;
  phase=t?"after":"initial";
  const tabs=$("trackTabs");tabs.replaceChildren();describe(q,t,r);
  const labels={initial:"轮初",before:"操作前",after:"操作后",final:"轮末"};
  function show(key,jump){
   phase=key;
   const slots=(key==="before"||key==="after"?t:r)[key];
   const first=film.get(q.round).start;
   let stamp=key==="final"?film.get(q.round).end:key==="initial"?first:key==="after"&&t.effective_s?t.effective_s:t.evidence?.[key]?.times?.at(-1);
   if(key==="after"&&t?.settled)stamp=t.settled.after.at(-1).t;
   if(key==="after"&&t?.guard?.current)stamp=t.guard.current.at(-1);
   if(key==="before"&&t?.guard?.previous?.length)stamp=t.guard.previous.at(-1);
   if(t?.stationary){
    const a=t.stationary.result;
    if(key==="before")stamp=a.previous.at(-1);
    if(key==="after")stamp=a.current[a.slot].at(-1);
   }
   if(stamp==null)stamp=key==="before"?q.before_s:q.after_s;
   if(jump)seek(stamp);
   for(const btn of tabs.children)btn.classList.toggle("on",btn.dataset.phase===key);
   $("phase").textContent="R"+fmt(q.round)+"  "+labels[key]+"　·　场上 "+Object.keys(slots).filter(s=>s.includes(",")).length+
     "　备战 "+Object.keys(slots).filter(s=>s.startsWith("h")).length+"　物品 "+Object.keys(slots).filter(s=>s.startsWith("t")).length;
   grid(q,t,slots)
  }
  for(const [key,caption] of Object.entries(labels)){
   if(!t&&["before","after"].includes(key))continue;
   const b=button(caption,()=>show(key,true));b.dataset.phase=key;tabs.append(b)
  }
  const related=$("links"),out=$("outcome");related.replaceChildren();out.replaceChildren();
  const land=landing(q);
  if(t){
   for(const ref of refs(q)){
    const c=[...Object.values(t.before),...Object.values(t.after)].find(x=>x.ref===ref);
    const n=c?.name||((ref===t.target_ref?t.target:ref===t.replaced_ref?t.replacement.lost:ref===t.peer?t.other:null)||t.name||q.name);
    related.append(chip(ref,n))
   }
   if(t.sources?.length)out.append(el("div","合成来源　"+t.sources.map(x=>(x.slot?spot(x.slot):"本次取得")+" "+x.ref).join("　＋　")));
   if(land)related.append(probe(names[land.basis]+" · "+spot(land.slot),land.t));
   if(t.target_ref)out.append(el("div","装备对象　"+identify(t.after[t.dest])));
   if(t.applied&&t.ref&&t.action==="sell")out.append(el("div","已移出队列　"+(t.name||"未读清")+" "+t.ref));
  }
  if(r.pending.length)out.append(el("div","本轮未定位　"+r.pending.map(identify).join("、"),"risk"));
  compare(q,r);show(phase,false)
 }
 return {matches,named,path,keywords,draw,highlight,clear,includes:q=>!chosen||refs(q).includes(chosen)}
})();
