# 设计思路 · 旅途收藏夹

## 打开时先看到下一次出发

出发前经常需要回答三个问题，去哪儿、还有几天、计划在哪儿。首页把目的地照片、旅行名和打开按钮放在一张票根左侧，右边单独留给倒计时和日期。回顾已完成旅行时，右栏改为旅行天数。重要信息可以直接阅读，装饰条码不承担验票或分享功能。

## 一次选择联动三个地方

参考 [Wanderlog](https://wanderlog.com/) 的地图与日程联动、[Tripsy](https://tripsy.app/) 的旅行资料组织方式，把用户已确认的出行流程收在时间轴、地图和详情里。桌面可同时看三栏，手机保留同一个选中项，切换视图后仍知道正在看哪一站。

<img src="screens/timeline.png" width="310" alt="手机宽度下的示例时间轴">

规划时先在草稿里改，退出有保留提示。两项安排撞时间时显示指向另一项的提示。出发前可以按「巡览」，让当天的地点按顺序依次高亮。使用者可以暂停或直接选下一站。没有真实路网数据时清楚标出示意用途。

## 把旅行放回地球上

![示例数据的交互式旅行星球](screens/globe.png)

地球入口放在首页标题旁，常用操作不必等待它加载。使用 [D3 正射投影](https://d3js.org/d3-geo/azimuthal) 与 Canvas 绘制海陆、经纬线、光照和标记。拖动会改变投影中心，切换旅行按短方向旋转到首个有效地点。没有点位或小屏难选时可以直接用列表。它是按球面投影绘制的交互视图，未引入 WebGL 引擎，也没有发送行程坐标给第三方地球服务。

## 让助手每一步都可核对

用户先看回答和检索来源，再看哪一项要改、旧值和新值。忽略不会影响行程。批量或删除时再次核对，应用后能在版本未变化时撤销。助手离线、繁忙或用户只读时，旅行本身仍可浏览。

## 素材和依赖

- 地理数据由 [world-atlas](https://github.com/topojson/world-atlas) 提供，使用 [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) 海陆轮廓，见 [WORLD-ATLAS-LICENSE](WORLD-ATLAS-LICENSE)。地球使用 110m，点位示意使用 50m 数据。两者都是示意用途。
- 图标来自 [Lucide](https://lucide.dev/)，许可见 [LUCIDE-LICENSE](LUCIDE-LICENSE)。巡览的播放、暂停符号使用简单几何图形。
- 五张示例封面按 [Unsplash 许可](https://unsplash.com/license) 保存在 `frontend/src/static`，作为占位氛围图。图片与具体行程无拍摄关系。原始图片索引为 [瀑布](https://images.unsplash.com/photo-1476610182048-b716b8518aae)、[海浪](https://images.unsplash.com/photo-1518837695005-2083093ee35b)、[京都](https://images.unsplash.com/photo-1493976040374-85c8e12f0c0e)、[山湖](https://images.unsplash.com/photo-1501785888041-af3ef285b470)、[森林](https://images.unsplash.com/photo-1473448912268-2022ce9509d8)。
- 本文和首页截图来自隔离预览的样例数据。日历和倒计时随初始化日期变化，真实供应商底图未纳入仓库预览图。
