// The practice window on a Mac: a small form with real, named controls. practice_window.py is the same form on Windows.
// Arguments: state file, "x,y" for its top left corner, first text of the Note field, 1 when Ready starts ticked.
#import <Cocoa/Cocoa.h>
@interface Flipped : NSView @end
@implementation Flipped - (BOOL)isFlipped { return YES; } @end
@interface Form : NSObject <NSApplicationDelegate>
@property NSWindow *window; @property Flipped *view; @property NSTextField *note, *status, *list;
@property NSButton *add, *ready, *send; @property NSMutableArray *notes; @property NSInteger sent; @property NSString *last; @property pid_t parent;
@end
static NSString *statePath, *place, *firstNote; static BOOL firstReady;
@implementation Form
- (NSTextField *)text:(NSString *)value at:(NSRect)box size:(CGFloat)size {
  NSTextField *label = [NSTextField labelWithString:value]; label.frame = box; label.font = [NSFont systemFontOfSize:size];
  [self.view addSubview:label]; return label;
}
- (NSButton *)button:(NSString *)title at:(NSRect)box does:(SEL)action {
  NSButton *button = [NSButton buttonWithTitle:title target:self action:action]; button.frame = box; [self.view addSubview:button]; return button;
}
- (void)applicationDidFinishLaunching:(NSNotification *)n {
  self.notes = [NSMutableArray array]; self.parent = getppid();
  NSMenu *bar = [NSMenu new], *edit = [[NSMenu alloc] initWithTitle:@"Edit"];
  [bar addItem:[NSMenuItem new]]; NSMenuItem *holder = [NSMenuItem new]; [bar addItem:holder]; holder.submenu = edit;
  [edit addItemWithTitle:@"Undo" action:@selector(undo:) keyEquivalent:@"z"];
  [edit addItemWithTitle:@"Select All" action:@selector(selectAll:) keyEquivalent:@"a"]; NSApp.mainMenu = bar;
  self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 900, 560) styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO];
  self.window.title = @"Stage notes"; self.window.releasedWhenClosed = NO; self.window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameAqua];
  self.view = [[Flipped alloc] initWithFrame:NSMakeRect(0, 0, 900, 560)]; self.window.contentView = self.view;
  [self text:@"Stage notes" at:NSMakeRect(40, 24, 400, 34) size:24];
  [self text:@"Note" at:NSMakeRect(40, 90, 100, 22) size:15];
  self.note = [[NSTextField alloc] initWithFrame:NSMakeRect(40, 118, 500, 30)]; self.note.font = [NSFont systemFontOfSize:16];
  self.note.accessibilityLabel = @"Note"; self.note.stringValue = firstNote; [self.view addSubview:self.note];
  self.add = [self button:@"Add note" at:NSMakeRect(560, 116, 140, 34) does:@selector(addNote:)];
  self.ready = [NSButton checkboxWithTitle:@"Ready" target:nil action:nil]; [self.ready sizeToFit];
  self.ready.frame = NSMakeRect(40, 180, self.ready.frame.size.width, 26);  // a press past the label would do nothing
  self.ready.state = firstReady ? NSControlStateValueOn : NSControlStateValueOff; [self.view addSubview:self.ready];
  self.send = [self button:@"Send" at:NSMakeRect(40, 236, 120, 34) does:@selector(sendNotes:)];
  self.status = [self text:@"Nothing added yet" at:NSMakeRect(40, 310, 700, 24) size:16];
  self.list = [self text:@"" at:NSMakeRect(40, 350, 700, 120) size:16];
  [self text:@"Rack code QX7-42" at:NSMakeRect(700, 530, 180, 14) size:8];
  int x = 0, y = 0; sscanf(place.UTF8String, "%d,%d", &x, &y);
  [self.window setFrameTopLeftPoint:NSMakePoint(x, NSScreen.screens[0].frame.size.height - y)];
  [self.window makeKeyAndOrderFront:nil]; [NSApp activateIgnoringOtherApps:YES];
  [NSTimer scheduledTimerWithTimeInterval:0.1 repeats:YES block:^(NSTimer *t) { [self write]; if (getppid() != self.parent) [NSApp terminate:nil]; }];
  [NSTimer scheduledTimerWithTimeInterval:600 repeats:NO block:^(NSTimer *t) { [NSApp terminate:nil]; }];
}
- (void)addNote:(id)sender {
  NSString *text = [self.note.stringValue copy]; self.status.stringValue = @"Saving...";
  dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 800 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
    [self.notes addObject:text]; self.list.stringValue = [self.notes componentsJoinedByString:@"\n"]; self.status.stringValue = @"Saved"; });
}
- (void)sendNotes:(id)sender { self.sent += 1; self.status.stringValue = @"Sent"; }
- (NSArray *)global:(NSRect)box {
  NSRect r = [self.window convertRectToScreen:[self.view convertRect:box toView:nil]];
  return @[@(r.origin.x), @(NSScreen.screens[0].frame.size.height - NSMaxY(r)), @(r.size.width), @(r.size.height)];
}
- (void)write {
  NSDictionary *state = @{@"pid": @(getpid()), @"rect": [self global:self.view.bounds], @"note": self.note.stringValue, @"notes": self.notes,
    @"ready": self.ready.state == NSControlStateValueOn ? @YES : @NO, @"sent": @(self.sent),
    @"spots": @{@"Note": [self global:self.note.frame], @"Add note": [self global:self.add.frame], @"Ready": [self global:self.ready.frame], @"Send": [self global:self.send.frame]}};
  NSData *data = [NSJSONSerialization dataWithJSONObject:state options:NSJSONWritingSortedKeys error:nil];
  NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
  if (![text isEqualToString:self.last] && [data writeToFile:statePath atomically:YES]) self.last = text;
}
@end
int main(int argc, const char *argv[]) { @autoreleasepool {
  if (argc != 5) return 2;
  statePath = @(argv[1]); place = @(argv[2]); firstNote = @(argv[3]); firstReady = argv[4][0] == '1';
  NSApplication *app = [NSApplication sharedApplication]; app.activationPolicy = NSApplicationActivationPolicyRegular;
  static Form *form; form = [Form new]; app.delegate = form; [app run];
} return 0; }
