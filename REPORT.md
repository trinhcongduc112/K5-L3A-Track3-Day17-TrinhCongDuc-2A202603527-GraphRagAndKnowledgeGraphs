# Báo cáo Lab Day 17 — Agent Knowledge Base

**Người nộp:** Trịnh Công Đức · **MSSV:** 2A202603527  
**Hỗ trợ:** Codex hỗ trợ triển khai, chạy benchmark và tổng hợp kết quả.  
**Cấu hình:** OpenAI Chat Completions, `gpt-4.1-mini` cho cả hai tier. Strong sinh, compile, trích triple và chấm điểm. Fast điều khiển retrieval và ghi chú wiki. Retrieval dùng BM25.

## 0–1. Thiết kế và corpus

Sáu hệ thống dùng cùng 25 câu, cùng strong model và cùng tiêu chí chấm. Năm hệ thống có retrieval dùng chung prompt sinh câu trả lời. Closed-book bỏ context và dùng prompt baseline riêng. `llm.imap` cộng usage của worker về luồng gọi. Benchmark tách chi phí judge khỏi chi phí trả lời.

Loader đọc `url`, `title`, `section`, `prev`, `next`, `links`, `symbols` và thêm `slug`, `markdown`. `links/next` phục vụ truy link của agent và cạnh đồ thị. `symbols` cấp dữ liệu cho `MENTIONS/MEMBER_OF`. Bộ câu hỏi có 13 single-hop, 4 multi-hop, 3 cross-component, 2 aggregation, 1 conflict và 2 unanswerable. Trước khi chạy, dự đoán flat khó nhất ở các câu nhiều bước hoặc có mâu thuẫn giữa các trang.

| Section | Trang | Section | Trang | Section | Trang |
|---|---:|---|---:|---|---:|
| about | 5 | examples | 13 | installing | 10 |
| basics | 8 | features | 12 | integrations | 6 |
| best-practices | 7 | graph-nexus | 3 | site | 1 |
| timeline-js | 24 | timeline-react | 21 | **Tổng** | **110** |

Phần Markdown ngắn nhất là `examples-teammessages` (105 ký tự), dài nhất là `graph-nexus-timeline-js-api` (41.246). Shingle 5 từ, Jaccard ≥ 0,5 cho **16 cặp gần trùng khác section**, đều là Timeline JS–React. Cặp `handling-time` đạt 0,978. Symbol phổ biến nhất là `Chart.load` (12 trang), `Chart.layout` (10) và `Chart.foreground` (8). Chunk gần trùng có thể chiếm nhiều vị trí trong top-k, trong khi bằng chứng trái nhau như q11 cần truy xuất nhiều trang.

## 2. Chunking và flat RAG

| Câu | Gold tìm được trong fixed top-6 | Gold tìm được trong heading top-6 |
|---|---:|---:|
| q01 | 1/1 | 1/1 |
| q06 | 2/2 | 2/2 |
| q07 | 1/1 | 1/1 |
| q09 | 1/2 | 1/2 |
| q11 | 2/3 | 3/3 |
| q21 | 1/1 | 1/1 |

Fixed tạo 499 chunk, heading tạo 812. Trên 23 câu có gold, recall trung bình là **92,03%** và **93,48%**, với **23/23** câu có ít nhất một gold ở cả hai chiến lược. Toàn bộ mức tăng đến từ q11. Breadcrumb thêm từ khóa của trang và mục vào đoạn trích. Tokenizer giữ tên API đầy đủ và tách các thành phần camelCase để BM25 vẫn khớp khi câu hỏi chỉ dùng một phần tên.

## 3. Agentic RAG

| Câu | Hành động và lý do dừng | Lượt gọi agentic / flat | Token vào/ra của agentic vs flat |
|---|---|---:|---:|
| q01, hỗ trợ WebGL | `answer` sau một lần judge, evidence đã đủ | 2 / 1 | 870/102 vs 550/46 |
| Điều hướng từ PDF Export | `open_page → follow_links → answer`. Nhận `#links` và liệt kê được trang kế tiếp Right-to-Left Text | 4 / 1 | 4.856/274 vs 806/7 |
| q24, giá giấy phép | `search → search → search → search`. Bước 4 không thêm evidence, generator từ chối | 5 / 1 | 5.248/143 vs 906/7 |

Câu điều hướng là phép thử bổ sung ngoài 25 câu benchmark để quan sát metadata liên kết. Trung bình benchmark, agentic thêm **1,16 lời gọi**, khoảng **687 token vào và 54 token ra** mỗi câu so với flat.

## 4. Compiled wiki

Wiki biên dịch **22 chủ đề từ 110 trang**, ánh xạ 16 bản gần trùng và ghi 8 dòng mâu thuẫn. Dòng nguyên văn trong chủ đề export:

> CONFLICT: PDF export described as requiring PDFKit and optionally SVG-to-PDFKit [graph-nexus-integrations-third-party-libraries] vs PDF writer described as built-in requiring no extra installation [graph-nexus-features-pdf-export].

[PDF Export, mục Dependencies](data/raw/graph-nexus-features-pdf-export.md#dependencies) nói không cần cài gì thêm. [Third Party Libraries](data/raw/graph-nexus-integrations-third-party-libraries.md) và [Security](data/raw/graph-nexus-about-security.md) nói PDFKit cần thiết, SVG-to-PDFKit tùy chọn. Corpus cho thấy hai tuyên bố trái nhau và không giải quyết tuyên bố nào áp dụng. Chi phí index wiki là **132 lượt gọi, 211.854/54.287 token vào/ra, 0,1716 USD**.

## 5. Knowledge graph

| Lớp | Node mới theo type | Cạnh theo quan hệ |
|---|---|---|
| Deterministic | 110 Page, 11 Section, 266 Symbol, 11 Object | 110 IN_SECTION, 95 NEXT, 347 LINKS_TO, 434 MENTIONS, 256 MEMBER_OF |
| LLM | 289 Feature, 257 Option, 184 Value, 96 Method, 61 Library, 55 Component, 32 Event, 30 Mode | 374 CONFIGURED_BY, 205 REQUIRES, 139 PART_OF, 134 DEFAULT_IS, 51 IGNORES, 51 ALTERNATIVE_TO, 16 INCOMPATIBLE_WITH, 10 REPLACED_BY |
| Derived | 0 | 1.367 MENTIONED_IN, 464 RELATED |

Graph đầy đủ có **1.402 node và 4.053 cạnh**. Trong 1.029 ứng viên, 980 được giữ. Lọc loại 38 sai ontology (**3,69%**), 10 sai evidence (**0,97%**) và 1 sai cấu trúc (**0,10%**). Index graph dùng **110 lượt gọi, 137.995/70.170 token và 0,1675 USD**.

Ba triple có ích gồm `PDF chart export REQUIRES PDFKit` từ [Security](data/raw/graph-nexus-about-security.md), `map mode INCOMPATIBLE_WITH view3d` từ [3D View](data/raw/graph-nexus-features-3d-view.md) và `layouts inside open combos DEFAULT_IS 'lens' for circular combos` từ [Combos](data/raw/graph-nexus-basics-combos.md). Triple sai `PDF chart export REQUIRES SVG-to-PDFKit` vẫn lọt vì trích dẫn thực sự có trong Security và schema hợp lệ. Từ “optionally” trong chính trích dẫn bác bỏ quan hệ `REQUIRES`.

## 6. GraphRAG | q11 và hub cut-off

| Thiết lập | Node | Cạnh | Gold trong context | Điểm |
|---|---:|---:|---:|---:|
| Flat top-6 | — | — | 3/3 | 0,5 |
| Graph, bậc hub > 40 | 216 | 410 | 3/3 | 0,5 |
| Graph, bỏ giới hạn hub | 461 | 986 | 3/3 | 0,5 |

Cả hai subgraph cho context có PDF Export, Security và Third Party Libraries. Flat còn có Architecture, Nexus Documentation và Chart Export. Flat tìm được **trang** PDF Export nhưng chunk thứ 6 thuộc Introduction, bỏ sót Dependencies. Bỏ hub cut-off làm đồ thị mở rộng hơn gấp đôi, nhưng phần context được chọn vẫn khoảng 2.559 token và sinh cùng câu trả lời. Graph ghép hai tuyên bố thành một lời giải thích theo hướng cần PDFKit, trong khi nguồn không cung cấp cách hòa giải đó.

## 7. Benchmark

| Hệ thống | Accuracy | Recall | Giây/câu | Lượt gọi | Token vào / ra | USD/câu | Lỗi |
|---|---:|---:|---:|---:|---:|---:|---:|
| closed_book | 52% | 0% | 2,71 | 1,0 | 52 / 46 | 0,0001 | 0 |
| flat | 98% | 93% | 5,80 | 1,0 | 1.000 / 87 | 0,0005 | 0 |
| agentic | 96% | 92% | 11,36 | 2,2 | 1.687 / 141 | 0,0009 | 0 |
| wiki | 74% | 85% | 2,09 | 1,0 | 1.602 / 93 | 0,0008 | 0 |
| graph | 94% | 89% | 1,99 | 1,0 | 2.563 / 92 | 0,0012 | 0 |
| hybrid | 96% | 98% | 2,17 | 1,0 | 2.658 / 94 | 0,0012 | 0 |

Theo judge, flat đứng đầu aggregation (100%), đồng hạng đầu ở single-hop, multi-hop, cross-component và unanswerable (100%), và cả sáu cùng 50% ở conflict. q18 minh họa hybrid kéo điểm từ 0,5 của graph lên 1 nhờ lấy thêm nguồn về thời hạn thông báo sáu tháng. q09 wiki có recall 1 nhưng từ chối, còn flat đạt 1 điểm với recall 0,5 vì một trang đã chứa đủ hai hành vi. q11 cho thấy recall trang cao vẫn có thể thiếu đoạn quyết định hoặc dẫn đến tổng hợp sai.

**Điểm hòa vốn.** Dùng `ceil(index_USD / (flat_USD/câu − hệ_thống_USD/câu))` khi mẫu số dương. Trung bình flat khoảng 0,000539 USD/câu, wiki 0,000789 và graph 0,001173. Wiki và graph đều không hòa vốn so với flat ở cấu hình này.

**Bootstrap ghép cặp 95%.** Lấy lại 25 câu có hoàn lại 1.000 lần, seed 17, ngưỡng 2,5% và 97,5%. Hiệu so với flat theo điểm phần trăm là closed-book **[-62; -30]**, wiki **[-40; -10]**, agentic **[-6; 0]**, graph **[-10; 0]** và hybrid **[-6; 0]**. Ba khoảng cuối chứa 0.

**Chấm lại bằng tay.** Trịnh Công Đức đối chiếu năm câu trả lời của Flat RAG với đáp án tham chiếu. Điểm tự chấm/judge là q06 **1/1** (đủ PageRank và degree), q07 **0,5/1** (thiếu betweenness khi dùng `directed:true`), q11 **0,5/0,5** (chỉ nêu một phía của mâu thuẫn), q16 **1/1** (đủ hành vi khi lưu và cách khôi phục link aggregation) và q25 **1/1** (từ chối đúng vì tài liệu không có hướng dẫn Svelte). Tổng điểm tự chấm là **4/5 điểm (80%)**. Điểm tự chấm trùng với judge ở **4/5 câu (80% đồng thuận)**.

Ở q07, câu trả lời xác định đúng PageRank có xét hướng và eigencentrality không xét hướng. Judge dựa vào hai ý đúng này và cho 1 điểm, bỏ sót yêu cầu thứ ba về betweenness với `directed:true`. Context top-6 có đoạn về PageRank và eigencentrality nhưng không có mục Betweenness. Điều này giúp giải thích vì sao câu trả lời thiếu ý, còn chênh lệch điểm đến từ việc judge không kiểm đủ các ý trong đáp án tham chiếu. Judge dùng cùng model với generator, nên có thể bỏ sót cùng chi tiết hoặc ưu tiên cách diễn đạt quen thuộc. Kết quả dựa trên 25 câu và một cấu hình. Chi phí theo biểu giá chuẩn, độ trễ có thể bị ảnh hưởng bởi các lượt gọi đồng thời. [Bảng đầy đủ](out/benchmark.md) · [Biểu giá model](https://developers.openai.com/api/docs/models/gpt-4.1-mini)

## 8. Khuyến nghị và bonus

Tôi chọn flat BM25 cho corpus này vì đạt 98% theo judge, trả lời với ít token và không tốn bước biên dịch wiki hay trích triple. Khi chất lượng câu mâu thuẫn quan trọng, tôi sẽ đo recall theo đoạn chứa mệnh đề đối lập và chấm tay các ca đó. Hybrid đáng thử nếu cần tăng độ phủ trang, vì đạt 98% recall, nhưng trong lần chạy này chưa tăng accuracy.

- **Bonus graph thắng.** Trên tám câu multi-hop, cross-component và conflict, graph kém flat **6,25 điểm phần trăm**, hybrid ngang flat. Cả hai dưới ngưỡng +15 điểm phần trăm.
- **Bonus Global Summaries.** Louvain tạo 8 cộng đồng, kích thước 31, 28, 23, 15, 5, 4, 2, 2. Chi phí index bổ sung **0,08454 USD**, 29 lượt gọi. Trên q07/q21, graph và Global Summaries đều đạt **0,5/1,0**, trung bình 75%. Global Summaries dùng khoảng **11.901 token đầu vào/câu**, so với **2.367** của graph trên hai câu này.
