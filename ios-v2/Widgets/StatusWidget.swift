import SwiftUI
import WidgetKit

/// Lock screen and home screen widgets: what the agent is doing right now.
/// The app writes the snapshot to the App Group whenever its state changes.
struct RbitStatusWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "RbitStatus", provider: StatusProvider()) { entry in
            StatusWidgetView(entry: entry)
                .containerBackground(for: .widget) { RB.bg }
                .widgetURL(URL(string: "rbit://"))
        }
        .configurationDisplayName("rbit")
        .description("Сколько задач в работе и ждёт ли агент ответа.")
        .supportedFamilies([.accessoryCircular, .accessoryRectangular, .accessoryInline, .systemSmall])
    }
}

struct StatusEntry: TimelineEntry {
    var date: Date
    var snapshot: WidgetSnapshot
}

struct StatusProvider: TimelineProvider {
    func placeholder(in context: Context) -> StatusEntry {
        StatusEntry(date: Date(), snapshot: WidgetSnapshot(
            running: 1, waiting: 0, doneToday: 3,
            headline: "Тесты авторизации", detail: "Шаг 3 из 7",
            progressDone: 3, progressTotal: 7, updatedAt: Date()
        ))
    }

    func getSnapshot(in context: Context, completion: @escaping (StatusEntry) -> Void) {
        completion(context.isPreview ? placeholder(in: context) : StatusEntry(date: Date(), snapshot: SharedStore.widgetSnapshot))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<StatusEntry>) -> Void) {
        let entry = StatusEntry(date: Date(), snapshot: SharedStore.widgetSnapshot)
        completion(Timeline(entries: [entry], policy: .after(Date().addingTimeInterval(15 * 60))))
    }
}

struct StatusWidgetView: View {
    @Environment(\.widgetFamily) private var family
    var entry: StatusEntry

    private var snapshot: WidgetSnapshot { entry.snapshot }

    var body: some View {
        switch family {
        case .accessoryCircular:
            if snapshot.waiting > 0 {
                ZStack {
                    AccessoryWidgetBackground()
                    Image(systemName: "hand.raised.fill").font(.system(size: 20))
                }
            } else if snapshot.running > 0 {
                Gauge(value: fraction) {
                    Text("rbit")
                } currentValueLabel: {
                    Text(snapshot.progressTotal > 0 ? "\(snapshot.progressDone)" : "…")
                }
                .gaugeStyle(.accessoryCircularCapacity)
            } else {
                ZStack {
                    AccessoryWidgetBackground()
                    VStack(spacing: 0) {
                        Image(systemName: "checkmark").font(.system(size: 13, weight: .bold))
                        Text("\(snapshot.doneToday)").font(.system(size: 17, weight: .semibold))
                    }
                }
            }
        case .accessoryRectangular:
            VStack(alignment: .leading, spacing: 1) {
                Text(snapshot.waiting > 0 ? "rbit · ждёт ответа" : "rbit")
                    .font(.system(size: 13, weight: .semibold))
                    .widgetAccentable()
                Text(snapshot.headline).font(.system(size: 14, weight: .medium)).lineLimit(1)
                Text(snapshot.detail).font(.system(size: 13)).foregroundStyle(.secondary).lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        case .accessoryInline:
            if snapshot.waiting > 0 {
                Label("rbit ждёт ответа", systemImage: "hand.raised.fill")
            } else if snapshot.running > 0 {
                Label("rbit · \(snapshot.headline)", systemImage: "bolt.fill")
            } else {
                Label("rbit · готово: \(snapshot.doneToday)", systemImage: "checkmark")
            }
        default:
            VStack(alignment: .leading, spacing: 6) {
                BitGlyph(emotion: emotion, size: 34)
                Spacer(minLength: 0)
                Text(caption)
                    .font(.system(size: 11, weight: .semibold))
                    .tracking(0.5)
                    .foregroundStyle(tint)
                Text(snapshot.headline)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(RB.text)
                    .lineLimit(2)
                Text(snapshot.detail)
                    .font(.system(size: 13))
                    .foregroundStyle(RB.text2)
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        }
    }

    private var fraction: Double {
        guard snapshot.progressTotal > 0 else { return 0.3 }
        return min(1, Double(snapshot.progressDone) / Double(snapshot.progressTotal))
    }

    private var emotion: BitEmotion {
        if snapshot.waiting > 0 { return .surprised }
        if snapshot.running > 0 { return .working }
        return snapshot.doneToday > 0 ? .success : .sleepy
    }

    private var caption: String {
        if snapshot.waiting > 0 { return "ЖДЁТ ОТВЕТА" }
        if snapshot.running > 0 { return "РАБОТАЕТ" }
        return "ТИХО"
    }

    private var tint: Color {
        if snapshot.waiting > 0 { return RB.laWaiting }
        if snapshot.running > 0 { return RB.accent }
        return RB.text3
    }
}
