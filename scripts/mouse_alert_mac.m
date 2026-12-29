// The windows of mouse_alert.py on a Mac. They are panels that never activate, so the app in front stays in front.
//   before SECONDS TITLE BODY   a countdown with a Cancel button on every screen; exit 0 at its end, 10 after Cancel
//   running SIGN AFTER          a sign at the top of every screen; it says AFTER once stdin ends, then goes
// It prints "shown SCREENS X Y" once the windows really are on screen (X Y: the middle of Cancel). Exit 12: nobody can see them.
#import <Cocoa/Cocoa.h>
#import <QuartzCore/QuartzCore.h>
enum { CANCELLED = 10, UNSEEN = 12 };
@interface Press : NSButton @end
@implementation Press - (BOOL)acceptsFirstMouse:(NSEvent *)event { return YES; } @end
@interface Alert : NSObject <NSApplicationDelegate>
@property NSMutableArray<NSPanel *> *panels; @property NSMutableArray<NSTextField *> *numbers, *signs;
@property NSArray<NSString *> *words; @property NSDate *end; @property Press *button; @property pid_t parent; @property BOOL running;
@end
@implementation Alert
- (NSPanel *)panel:(NSRect)box color:(NSColor *)color {
  NSPanel *panel = [[NSPanel alloc] initWithContentRect:box styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
                                                backing:NSBackingStoreBuffered defer:NO];
  panel.releasedWhenClosed = NO; panel.hidesOnDeactivate = NO; panel.becomesKeyOnlyIfNeeded = YES; panel.level = NSScreenSaverWindowLevel;
  panel.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary | NSWindowCollectionBehaviorStationary;
  panel.backgroundColor = color; [self.panels addObject:panel]; return panel;
}
- (NSTextField *)text:(NSString *)value in:(NSPanel *)panel at:(NSRect)box size:(CGFloat)size bold:(BOOL)bold {
  NSTextField *label = [NSTextField wrappingLabelWithString:value]; label.frame = box; label.textColor = NSColor.whiteColor;
  label.alignment = NSTextAlignmentCenter; label.selectable = NO;
  label.font = bold ? [NSFont boldSystemFontOfSize:size] : [NSFont systemFontOfSize:size];
  // Long words get smaller, so that their end is never cut off
  while (size > 9 && [label.cell cellSizeForBounds:NSMakeRect(0, 0, box.size.width, 10000)].height > box.size.height)
    label.font = bold ? [NSFont boldSystemFontOfSize:--size] : [NSFont systemFontOfSize:--size];
  [panel.contentView addSubview:label]; return label;
}
- (NSColor *)red { return [NSColor colorWithSRGBRed:0.70 green:0.07 blue:0.07 alpha:1]; }
- (void)applicationDidFinishLaunching:(NSNotification *)note {
  self.panels = [NSMutableArray array]; self.numbers = [NSMutableArray array]; self.signs = [NSMutableArray array]; self.parent = getppid();
  for (NSScreen *screen in NSScreen.screens) {
    NSRect all = screen.frame, free = screen.visibleFrame;
    if (self.running) {
      CGFloat width = MIN(960, all.size.width - 40);
      NSPanel *panel = [self panel:NSMakeRect(NSMidX(all) - width / 2, NSMaxY(free) - 32, width, 30) color:self.red];
      panel.ignoresMouseEvents = YES;
      [self.signs addObject:[self text:self.words[0] in:panel at:NSMakeRect(8, 5, width - 16, 19) size:13 bold:YES]];
    } else {
      NSPanel *panel = [self panel:NSMakeRect(NSMidX(all) - 340, NSMidY(all) - 210, 680, 420) color:self.red];
      [self text:self.words[1] in:panel at:NSMakeRect(30, 340, 620, 40) size:26 bold:YES];
      [self text:self.words[2] in:panel at:NSMakeRect(40, 230, 600, 100) size:17 bold:NO];
      [self.numbers addObject:[self text:@"" in:panel at:NSMakeRect(40, 105, 600, 110) size:88 bold:YES]];
      Press *button = [Press buttonWithTitle:@"" target:self action:@selector(cancel:)]; button.frame = NSMakeRect(190, 26, 300, 60);
      button.bordered = NO; button.wantsLayer = YES; button.layer.backgroundColor = NSColor.whiteColor.CGColor; button.layer.cornerRadius = 10;
      button.attributedTitle = [[NSAttributedString alloc] initWithString:@"Cancel the test"
        attributes:@{NSFontAttributeName: [NSFont boldSystemFontOfSize:22], NSForegroundColorAttributeName: self.red}];
      [panel.contentView addSubview:button]; if (!self.button) self.button = button;
    }
  }
  if (!self.running) self.end = [NSDate dateWithTimeIntervalSinceNow:self.words[0].doubleValue];
  [self tick];
  for (NSPanel *panel in self.panels) [panel orderFrontRegardless];
  if (!self.running) [[NSSound soundNamed:@"Sosumi"] play];
  dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 300 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ [self say]; });
  [NSTimer scheduledTimerWithTimeInterval:0.1 repeats:YES block:^(NSTimer *timer) { [self tick]; }];
}
- (void)say {
  NSDictionary *session = CFBridgingRelease(CGSessionCopyCurrentDictionary());
  NSArray *rows = CFBridgingRelease(CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID));
  int seen = 0; BOOL awake = NO;
  for (NSDictionary *row in rows) seen += [row[(id)kCGWindowOwnerPID] intValue] == getpid();
  for (NSScreen *screen in NSScreen.screens) awake |= !CGDisplayIsAsleep([screen.deviceDescription[@"NSScreenNumber"] unsignedIntValue]);
  if (!session || [session[@"CGSSessionScreenIsLocked"] boolValue] || !awake || !seen || seen < (int)self.panels.count) exit(UNSEEN);
  NSRect at = self.button ? [self.button.window convertRectToScreen:[self.button convertRect:self.button.bounds toView:nil]] : NSZeroRect;
  printf("shown %d %.0f %.0f\n", seen, NSMidX(at), NSScreen.screens[0].frame.size.height - NSMidY(at)); fflush(stdout);
  if (self.running) dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
    char byte; while (read(0, &byte, 1) > 0); dispatch_async(dispatch_get_main_queue(), ^{ [self over]; }); });
}
- (void)tick {
  if (self.running) return;
  if (getppid() != self.parent) exit(UNSEEN);
  double left = self.end.timeIntervalSinceNow;
  if (left <= 0) [self closeWith:0];
  for (NSTextField *number in self.numbers) number.stringValue = [NSString stringWithFormat:@"%.0f", ceil(left)];
}
- (void)cancel:(id)sender { [self closeWith:CANCELLED]; }
- (void)closeWith:(int)code { for (NSPanel *panel in self.panels) [panel orderOut:nil]; [CATransaction flush]; exit(code); }
- (void)over {
  for (NSPanel *panel in self.panels) panel.backgroundColor = [NSColor colorWithSRGBRed:0.05 green:0.42 blue:0.16 alpha:1];
  for (NSTextField *sign in self.signs) sign.stringValue = self.words[1];
  [[NSSound soundNamed:@"Glass"] play];
  [NSTimer scheduledTimerWithTimeInterval:8 repeats:NO block:^(NSTimer *timer) { [self closeWith:0]; }];
}
@end
int main(int argc, const char *argv[]) { @autoreleasepool {
  Alert *alert = [Alert new]; alert.running = argc == 4 && !strcmp(argv[1], "running");
  if (!alert.running && !(argc == 5 && !strcmp(argv[1], "before"))) return 2;
  NSMutableArray *words = [NSMutableArray array]; for (int i = 2; i < argc; i++) [words addObject:@(argv[i])];
  alert.words = words;
  NSApplication *app = NSApplication.sharedApplication; [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
  static Alert *kept; kept = alert; app.delegate = alert; [app run];
} return 2; }
