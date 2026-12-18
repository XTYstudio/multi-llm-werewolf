# Render the English summary with base R graphics.
args <- commandArgs(trailingOnly = TRUE)
folder <- if (length(args)) args[1] else "analysis"
read_table <- function(name) read.csv(file.path(folder, name), check.names = FALSE)

wins <- read_table("role-win-rates.csv")
votes <- read_table("village-voting.csv")
survival <- read_table("wolf-survival.csv")
labels <- c("GPT", "Claude", "Gemini", "DeepSeek", "Kimi")
colors <- c("#3057a5", "#753a82", "#177c82", "#9f4b0c", "#4e7020")

panel <- function(data, metric, title, rate = TRUE, counts = NULL) {
  value <- data[[metric]]
  low <- data[["95% CI Low"]]
  high <- data[["95% CI High"]]
  positions <- rev(seq_along(value))
  ticks <- if (rate) seq(0, 1, 0.25) else seq(1, 2.5, 0.5)
  bounds <- if (rate) c(-0.035, 1.14) else c(0.94, 2.65)
  plot(value, positions, type = "n", xlim = bounds, ylim = c(0.55, 5.45),
       axes = FALSE, xlab = "", ylab = "")
  abline(v = ticks, col = "#dfe4eb")
  axis(1, ticks, if (rate) paste0(100 * ticks, "%") else ticks,
       cex.axis = 0.9, col = "#9aa5b2", col.axis = "#435165")
  axis(2, at = positions, labels = labels, las = 1, tick = FALSE,
       cex.axis = 0.94, col.axis = "#233247")
  segments(low, positions, high, positions, col = colors, lwd = 2)
  points(value, positions, col = colors, pch = ifelse(low == high, 5, 19), cex = 1.2)
  if (!is.null(counts)) {
    text(rep(1.125, length(value)), positions, counts, adj = 1, cex = 0.74, col = "#435165")
  } else {
    text(rep(2.62, length(value)), positions, sprintf("%.2f", value), adj = 1,
         cex = 0.74, col = "#435165")
  }
  mtext(title, side = 3, line = 0.65, adj = 0, font = 2, col = "#14243a", cex = 1.06)
}

draw <- function() {
  par(mfrow = c(2, 3), mar = c(3.0, 5.0, 2.1, 1.35), oma = c(3.1, 1, 4, 1))
  for (role in c("Werewolf", "Villager", "Seer", "Witch")) {
    data <- wins[wins$Role == role, ]
    panel(data, "Win Rate", paste(role, "win rate"), counts = paste(data$Wins, data$Seats, sep = "/"))
  }
  panel(votes, "Hit Rate", "Village vote hit rate",
        counts = paste(votes[["Wolf Votes"]], votes[["Non-abstaining Ballots"]], sep = "/"))
  panel(survival, "Mean Observed Day", "Mean wolf survival (days)", rate = FALSE)
  mtext("Multi-LLM Werewolf  |  30-game benchmark", side = 3, outer = TRUE, line = 1.6,
        adj = 0, cex = 1.55, font = 2, col = "#14243a")
  mtext("Lines show 95% block bootstrap intervals. Open diamonds mark zero-width intervals.",
        side = 1, outer = TRUE, line = 1, adj = 0, cex = 0.9, col = "#435165")
  mtext("Vote hit rate excludes abstentions. Wolves still alive at game end use the final day.",
        side = 1, outer = TRUE, line = 0, adj = 0, cex = 0.9, col = "#435165")
}
png(file.path(folder, "model-performance.png"), width = 1680, height = 1000, res = 150)
draw()
invisible(dev.off())
pdf(file.path(folder, "model-performance.pdf"), width = 11.2, height = 6.67)
draw()
invisible(dev.off())
